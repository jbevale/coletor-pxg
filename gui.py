"""
Interface do coletor de arbustos (PokeXGames).
Rode com:  python gui.py   (ou dê dois cliques em iniciar.bat)
"""

import os
import queue
import sys
import time
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

import cv2

import coletor

AJUSTES = [
    # (variável em coletor.py, rótulo, mínimo, máximo, passo)
    ("LIMIAR_PRONTO", "Exigência p/ achar arbusto", 0.50, 0.95, 0.01),
    ("TEMPO_POR_TILE", "Segundos por tile andado", 0.10, 0.60, 0.01),
    ("TEMPO_COLETA", "Espera após Ctrl+F (s)", 0.8, 5.0, 0.1),
    ("ESPERA_SEM_ARBUSTO", "Modo livre: espera sem arbusto (s)", 1.0, 15.0, 0.5),
    ("ESPERA_ENTRE_VOLTAS", "Rota: pausa no fim da volta (s)", 0.0, 60.0, 1.0),
    ("PASSO_GRAVACAO", "Rota: gravar ponto a cada N tiles", 1, 10, 1),
]
OPCOES = [
    ("AVISAR_MINIGAME", "Pausar e apitar quando aparecer o minigame"),
    ("PULAR_COOLDOWN", "Rota: pular recurso que já está em cooldown"),
    ("GRAVAR_AUTO", "Rota: gravar pontos sozinho enquanto eu ando"),
]

FUNDO = "#1e1f24"
CARTAO = "#2a2c33"
TEXTO = "#e8e8ea"
SUAVE = "#9a9ca5"
VERDE = "#3ecf6e"
AMARELO = "#f2c744"
VERMELHO = "#ff6b6b"


class App:
    def __init__(self, root):
        self.root = root
        self.bot = coletor.Coletor()
        self.fila = queue.Queue()
        self.bot.ao_log = lambda msg: self.fila.put(("log", msg))
        self.bot.ao_estado = lambda: self.fila.put(("estado", None))
        self.bot.ao_minigame = lambda: self.fila.put(("minigame", None))
        self.bot.ao_rota = lambda: self.fila.put(("rota", None))
        self._carregar_ajustes()

        root.title("Coletor PXG")
        root.configure(bg=FUNDO)
        root.geometry("460x760")
        root.minsize(420, 620)
        self._estilo()
        abas = ttk.Notebook(root)
        abas.pack(fill="both", expand=True, padx=8, pady=8)
        self.aba_col = ttk.Frame(abas, style="Fundo.TFrame")
        self.aba_rota = ttk.Frame(abas, style="Fundo.TFrame")
        self.aba_cfg = ttk.Frame(abas, style="Fundo.TFrame")
        abas.add(self.aba_col, text="  Coletor  ")
        abas.add(self.aba_rota, text="  Rota  ")
        abas.add(self.aba_cfg, text="  Configuração  ")
        self._montar_coletor()
        self._montar_rota()
        self._montar_config()

        self._atualizar_estado()
        self._atualizar_rota()
        self._iniciar_teclas()
        self.root.after(100, self._processar_fila)
        self.root.after(1000, self._relogio)

        self.log("Coletor pronto.")
        if not self.bot.calibrado():
            self.log("Primeiro passo: aba Configuração → calibrar personagem e tile.")

    # ================================================================ visual
    def _estilo(self):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure(".", background=FUNDO, foreground=TEXTO, font=("Segoe UI", 10))
        st.configure("Fundo.TFrame", background=FUNDO)
        st.configure("Cartao.TFrame", background=CARTAO)
        st.configure("Cartao.TLabel", background=CARTAO, foreground=TEXTO)
        st.configure("Suave.TLabel", background=CARTAO, foreground=SUAVE, font=("Segoe UI", 9))
        st.configure("Titulo.TLabel", background=CARTAO, foreground=SUAVE,
                     font=("Segoe UI", 9, "bold"))
        st.configure("Numero.TLabel", background=CARTAO, foreground=TEXTO,
                     font=("Segoe UI", 16, "bold"))
        st.configure("TButton", background="#3a3d47", foreground=TEXTO, borderwidth=0,
                     padding=(8, 6))
        st.map("TButton", background=[("active", "#4a4e5a"), ("disabled", "#2f3138")],
               foreground=[("disabled", "#666")])
        st.configure("Grande.TButton", font=("Segoe UI", 12, "bold"), padding=(10, 10))
        st.configure("Grava.TButton", font=("Segoe UI", 11, "bold"), padding=(10, 8))
        st.configure("TCheckbutton", background=CARTAO, foreground=TEXTO)
        st.map("TCheckbutton", background=[("active", CARTAO)])
        st.configure("TRadiobutton", background=CARTAO, foreground=TEXTO)
        st.map("TRadiobutton", background=[("active", CARTAO)])
        st.configure("TNotebook", background=FUNDO, borderwidth=0)
        st.configure("TNotebook.Tab", background="#2f3138", foreground=SUAVE, padding=(8, 5))
        st.map("TNotebook.Tab", background=[("selected", CARTAO)],
               foreground=[("selected", TEXTO)])

    def _cartao(self, pai, titulo, expandir=False):
        f = ttk.Frame(pai, style="Cartao.TFrame", padding=12)
        f.pack(fill="both" if expandir else "x", expand=expandir, pady=(0, 8))
        ttk.Label(f, text=titulo.upper(), style="Titulo.TLabel").pack(anchor="w")
        return f

    def _dica(self, pai, texto):
        ttk.Label(pai, text=texto, style="Suave.TLabel", wraplength=400,
                  justify="left").pack(anchor="w", pady=(4, 6))

    def _grade(self, pai, botoes, colunas=2):
        g = ttk.Frame(pai, style="Cartao.TFrame")
        g.pack(fill="x")
        for i, (txt, fn) in enumerate(botoes):
            b = ttk.Button(g, text=txt, command=fn)
            b.grid(row=i // colunas, column=i % colunas, sticky="ew", padx=2, pady=2)
        for c in range(colunas):
            g.columnconfigure(c, weight=1)
        return g

    # ---------------------------------------------------------------- aba Coletor
    def _montar_coletor(self):
        topo = self._cartao(self.aba_col, "Coletor")
        linha = ttk.Frame(topo, style="Cartao.TFrame")
        linha.pack(fill="x", pady=(6, 8))
        self.lbl_estado = tk.Label(linha, text="", bg=CARTAO, font=("Segoe UI", 13, "bold"))
        self.lbl_estado.pack(side="left")
        self.var_topo = tk.BooleanVar(value=True)
        ttk.Checkbutton(linha, text="Sempre visível", variable=self.var_topo,
                        command=lambda: self.root.attributes("-topmost",
                                                             self.var_topo.get())).pack(side="right")
        self.root.attributes("-topmost", True)

        modos = ttk.Frame(topo, style="Cartao.TFrame")
        modos.pack(fill="x", pady=(0, 8))
        self.var_modo = tk.StringVar(value=self.bot.cfg.get("modo", "livre"))
        self.bot.modo = self.var_modo.get()
        ttk.Radiobutton(modos, text="Livre (arbustos à vista)", value="livre",
                        variable=self.var_modo, command=self._mudou_modo).pack(side="left")
        ttk.Radiobutton(modos, text="Seguir rota gravada", value="rota",
                        variable=self.var_modo, command=self._mudou_modo).pack(side="left",
                                                                              padx=(12, 0))
        self.btn_ligar = ttk.Button(topo, text="", style="Grande.TButton",
                                    command=self.bot.alternar)
        self.btn_ligar.pack(fill="x")

        nums = ttk.Frame(topo, style="Cartao.TFrame")
        nums.pack(fill="x", pady=(10, 0))
        self.lbl_num = {}
        for i, (chave, rot) in enumerate([("col", "Coletados"), ("hora", "Por hora"),
                                          ("tempo", "Tempo"), ("falha", "Falhas")]):
            c = ttk.Frame(nums, style="Cartao.TFrame")
            c.grid(row=0, column=i, sticky="w", padx=(0, 20))
            self.lbl_num[chave] = ttk.Label(c, text="0", style="Numero.TLabel")
            self.lbl_num[chave].pack(anchor="w")
            ttk.Label(c, text=rot, style="Suave.TLabel").pack(anchor="w")
        self.lbl_pos = ttk.Label(topo, text="", style="Suave.TLabel")
        self.lbl_pos.pack(anchor="w", pady=(8, 0))

        reg = self._cartao(self.aba_col, "Registro", expandir=True)
        self.txt = tk.Text(reg, height=10, bg="#17181c", fg=TEXTO, bd=0,
                           font=("Consolas", 9), wrap="word", state="disabled")
        self.txt.pack(fill="both", expand=True, pady=(6, 0))
        ttk.Label(self.aba_col, style="Suave.TLabel", background=FUNDO,
                  text="Atalhos: F8 liga/pausa • F7 grava rota • F12 fecha").pack(anchor="w")

    # ---------------------------------------------------------------- aba Rota
    def _montar_rota(self):
        g = self._cartao(self.aba_rota, "Gravar rota")
        self._dica(g, "1) Fique no começo do trajeto e aperte Gravar (F7).\n"
                      "2) Ande pelo caminho normalmente: os pontos são gravados sozinhos.\n"
                      "3) Em cada recurso: fique colado nele (não na diagonal), mouse em cima "
                      "e aperte Ctrl+F (ou F3). Ele coleta e grava o SQM.\n"
                      "4) Volte para perto do começo e aperte F7 para terminar.")
        self.btn_gravar = ttk.Button(g, text="", style="Grava.TButton",
                                     command=self.bot.alternar_gravacao)
        self.btn_gravar.pack(fill="x", pady=(0, 4))
        self._grade(g, [("Marcar ponto aqui  (F2)", self.bot.marcar_ponto),
                        ("Marcar recurso  (F3)", self.bot.marcar_recurso)])

        lst = self._cartao(self.aba_rota, "Passos da rota", expandir=True)
        self.lbl_resumo = ttk.Label(lst, text="", style="Suave.TLabel")
        self.lbl_resumo.pack(anchor="w", pady=(4, 4))
        quadro = ttk.Frame(lst, style="Cartao.TFrame")
        quadro.pack(fill="both", expand=True)
        self.lista = tk.Listbox(quadro, bg="#17181c", fg=TEXTO, bd=0, highlightthickness=0,
                                selectbackground="#3a5a8a", font=("Consolas", 9),
                                activestyle="none")
        barra = ttk.Scrollbar(quadro, command=self.lista.yview)
        self.lista.config(yscrollcommand=barra.set)
        self.lista.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        self._grade(lst, [("Apagar passo selecionado", self._apagar_passo),
                          ("Nova rota (apagar tudo)", self._nova_rota),
                          ("Salvar rota como...", self._salvar_rota),
                          ("Abrir rota...", self._abrir_rota)])

    # ---------------------------------------------------------------- aba Configuração
    def _montar_config(self):
        canvas = tk.Canvas(self.aba_cfg, bg=FUNDO, highlightthickness=0)
        barra = ttk.Scrollbar(self.aba_cfg, command=canvas.yview)
        interno = ttk.Frame(canvas, style="Fundo.TFrame")
        interno.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        janela = canvas.create_window((0, 0), window=interno, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(janela, width=e.width))
        canvas.configure(yscrollcommand=barra.set)
        canvas.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units"))

        cal = self._cartao(interno, "1. Personagem e tile")
        self._dica(cal, "Clique e, em 3 segundos, deixe o mouse no lugar indicado dentro do jogo "
                        "(ou use a tecla de atalho com o mouse no lugar).")
        self._grade(cal, [
            ("Meio do personagem  (F9)", lambda: self._em_3s(self.bot.calibrar_centro, "Personagem")),
            ("Tile à direita dele  (F10)", lambda: self._em_3s(self.bot.calibrar_tile, "Tile")),
        ])
        self.lbl_cal = ttk.Label(cal, text="", style="Suave.TLabel")
        self.lbl_cal.pack(anchor="w", pady=(6, 0))

        co = self._cartao(interno, "2. Coordenadas (necessário para a rota)")
        self._dica(co, "a) Marque o meio do texto das coordenadas, em cima do minimapa, "
                       "ex: (4188, 3904, 7).\n"
                       "b) Clique em Ensinar e digite exatamente o que aparece. Repita em lugares "
                       "diferentes até ele aprender todos os dígitos de 0 a 9.")
        self._grade(co, [
            ("Marcar coordenadas", lambda: self._em_3s(self.bot.calibrar_coord, "Coordenadas")),
            ("Ensinar leitura", self._ensinar),
            ("Testar leitura", self._testar_leitura),
        ], colunas=3)
        self.lbl_coord = ttk.Label(co, text="", style="Suave.TLabel", wraplength=400)
        self.lbl_coord.pack(anchor="w", pady=(6, 0))

        mo = self._cartao(interno, "3. Modelos de arbusto")
        self._dica(mo, "Deixa a detecção mais precisa. Mouse em cima do arbusto no jogo.")
        self._grade(mo, [
            ("Arbusto pronto  (F6)",
             lambda: self._em_3s(lambda: self.bot.capturar_modelo("pronto"), "Modelo")),
            ("Arbusto em cooldown  (F5)",
             lambda: self._em_3s(lambda: self.bot.capturar_modelo("cooldown"), "Modelo")),
            ("Ver o que o bot enxerga  (F4)", self.ver_debug),
        ])

        aj = self._cartao(interno, "4. Ajustes")
        for nome, rot, mn, mx, passo in AJUSTES:
            linha = ttk.Frame(aj, style="Cartao.TFrame")
            linha.pack(fill="x", pady=(6, 0))
            ttk.Label(linha, text=rot, style="Cartao.TLabel").pack(side="left")
            var = tk.DoubleVar(value=getattr(coletor, nome))
            val = ttk.Label(linha, text="", style="Cartao.TLabel", width=5, anchor="e")
            val.pack(side="right")
            ttk.Scale(aj, from_=mn, to=mx, variable=var,
                      command=lambda _v, n=nome, v=var, l=val, p=passo:
                      self._mudou(n, v, l, p)).pack(fill="x")
            self._mudou(nome, var, val, passo, salvar=False)
        for nome, rot in OPCOES:
            var = tk.BooleanVar(value=getattr(coletor, nome))
            ttk.Checkbutton(aj, text=rot, variable=var,
                            command=lambda n=nome, v=var: self._mudou_opcao(n, v)).pack(
                anchor="w", pady=(6, 0))
        self._atualizar_cfg()

    # ================================================================ ações
    def _em_3s(self, fn, nome, n=3):
        if n == 0:
            fn()
            self._atualizar_cfg()
            return
        self.lbl_cal.config(text=f"{nome}: deixe o mouse no lugar... {n}")
        self.root.after(1000, lambda: self._em_3s(fn, nome, n - 1))

    def _mudou_modo(self):
        if self.bot.ligado.is_set():
            self.log("Pause antes de trocar de modo.")
            self.var_modo.set(self.bot.modo)
            return
        self.bot.modo = self.var_modo.get()
        self.bot.cfg["modo"] = self.bot.modo
        self.bot._salvar_config()

    def _mudou(self, nome, var, lbl, passo, salvar=True):
        v = round(round(var.get() / passo) * passo, 2)
        if passo >= 1:
            v = int(v)
        setattr(coletor, nome, v)
        lbl.config(text=f"{v:g}")
        if salvar:
            self._salvar_ajustes()

    def _mudou_opcao(self, nome, var):
        setattr(coletor, nome, var.get())
        self._salvar_ajustes()

    def _carregar_ajustes(self):
        for nome, valor in self.bot.cfg.get("ajustes", {}).items():
            if hasattr(coletor, nome):
                setattr(coletor, nome, valor)

    def _salvar_ajustes(self):
        nomes = [a[0] for a in AJUSTES] + [o[0] for o in OPCOES]
        self.bot.cfg["ajustes"] = {n: getattr(coletor, n) for n in nomes}
        self.bot._salvar_config()

    def _ensinar(self):
        texto = simpledialog.askstring(
            "Ensinar leitura",
            "Digite exatamente a coordenada que aparece no jogo AGORA\n(ex: (4188, 3904, 7)):",
            parent=self.root)
        if not texto:
            return
        ok, msg = self.bot.ensinar_coord(texto)
        self.log(("✔ " if ok else "✗ ") + msg)
        self._atualizar_cfg()

    def _testar_leitura(self):
        texto, caminho = self.bot.testar_coord()
        if caminho is None:
            self.log(texto)
            return
        pos = self.bot.leitor.ler(self.bot.recorte_coord(self.bot.tela()))
        self.log(f"Leitura: '{texto}' → {pos if pos else 'não entendi'}")
        jan = tk.Toplevel(self.root)
        jan.title("Recorte das coordenadas (em cima: tela, embaixo: o que o bot usa)")
        jan.attributes("-topmost", True)
        foto = tk.PhotoImage(file=caminho)
        lbl = tk.Label(jan, image=foto)
        lbl.image = foto
        lbl.pack()
        ttk.Label(jan, text=f"Li: {texto}   →   {pos if pos else 'não entendi'}").pack(pady=6)

    def ver_debug(self):
        self.bot.salvar_debug()
        caminho = os.path.join(coletor.AQUI, "debug.png")
        if not os.path.exists(caminho):
            return
        img = cv2.imread(caminho)
        esc = min(1.0, 900 / img.shape[1])
        prev = os.path.join(coletor.AQUI, "debug_preview.png")
        cv2.imwrite(prev, cv2.resize(img, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA))
        jan = tk.Toplevel(self.root)
        jan.title("O que o bot enxerga  (verde = pronto, vermelho = cooldown)")
        jan.attributes("-topmost", True)
        foto = tk.PhotoImage(file=prev)
        lbl = tk.Label(jan, image=foto)
        lbl.image = foto
        lbl.pack()

    def _apagar_passo(self):
        sel = self.lista.curselection()
        if sel:
            self.bot.remover_passo(sel[0])

    def _nova_rota(self):
        if self.bot.gravando or self.bot.ligado.is_set():
            self.log("Pare a gravação/coletor antes de apagar a rota.")
            return
        self.bot.limpar_rota()

    def _salvar_rota(self):
        c = filedialog.asksaveasfilename(initialdir=coletor.PASTA_ROTAS, defaultextension=".json",
                                         filetypes=[("Rota", "*.json")], parent=self.root)
        if c:
            self.bot.salvar_rota(c)

    def _abrir_rota(self):
        if self.bot.ligado.is_set() or self.bot.gravando:
            self.log("Pause antes de abrir outra rota.")
            return
        c = filedialog.askopenfilename(initialdir=coletor.PASTA_ROTAS,
                                       filetypes=[("Rota", "*.json")], parent=self.root)
        if c:
            self.bot.abrir_rota(c)

    def log(self, msg):
        self.txt.config(state="normal")
        self.txt.insert("end", time.strftime("%H:%M:%S ") + str(msg).strip() + "\n")
        self.txt.see("end")
        self.txt.config(state="disabled")

    # ================================================================ atualização
    def _atualizar_estado(self):
        b = self.bot
        if b.gravando:
            self.lbl_estado.config(text="● Gravando rota", fg=VERMELHO)
        elif b.ligado.is_set():
            self.lbl_estado.config(text="● Coletando", fg=VERDE)
        else:
            self.lbl_estado.config(text="⏸ Pausado", fg=AMARELO)
        self.btn_ligar.config(text="Pausar  (F8)" if b.ligado.is_set() else "Ligar  (F8)")
        self.btn_gravar.config(text="■ Parar gravação  (F7)" if b.gravando
                               else "● Gravar rota  (F7)")

    def _atualizar_rota(self):
        b = self.bot
        with b.trava_rota:
            itens = list(b.rota)
        self.lista.delete(0, "end")
        for i, it in enumerate(itens):
            self.lista.insert("end", f"{i + 1:>3}. {b.descrever(it)}")
            if it["tipo"] == "coletar":
                self.lista.itemconfig(i, fg=VERDE)
            elif it["tipo"] == "escada":
                self.lista.itemconfig(i, fg=AMARELO)
        if b.passo_atual is not None and b.passo_atual < len(itens) and b.ligado.is_set():
            self.lista.itemconfig(b.passo_atual, bg="#2f4a2f")
            self.lista.see(b.passo_atual)
        elif itens and b.gravando:
            self.lista.see("end")
        n_c = sum(1 for i in itens if i["tipo"] == "coletar")
        self.lbl_resumo.config(text=f"{len(itens)} passos • {n_c} recursos • "
                                    f"{b.voltas} voltas completas")

    def _atualizar_cfg(self):
        b = self.bot
        if b.calibrado():
            self.lbl_cal.config(text=f"✔ Personagem em {tuple(b.cfg['centro'])}, tile de "
                                     f"{b.cfg['tile']}px • modelos: {len(b.prontos)} prontos / "
                                     f"{len(b.cooldowns)} cooldown")
        else:
            self.lbl_cal.config(text="Ainda não calibrado.")
        partes = ["✔ posição marcada" if "coord" in b.cfg else "✗ posição não marcada"]
        falta = b.leitor.digitos_faltando()
        partes.append("✔ sabe ler todos os dígitos" if not falta
                      else f"faltam aprender: {' '.join(falta)}")
        self.lbl_coord.config(text=" • ".join(partes))

    def _relogio(self):
        b = self.bot
        self.lbl_num["col"].config(text=str(b.coletados))
        self.lbl_num["falha"].config(text=str(b.falhas))
        if b.inicio:
            seg = int(time.time() - b.inicio)
            self.lbl_num["tempo"].config(text=f"{seg // 3600}:{seg // 60 % 60:02d}")
            self.lbl_num["hora"].config(text=str(int(b.coletados * 3600 / max(seg, 60))))
        if b.ultima_pos:
            self.lbl_pos.config(text=f"Última posição lida: {b.ultima_pos}")
        self.root.after(1000, self._relogio)

    def _processar_fila(self):
        rota_mudou = False
        while not self.fila.empty():
            tipo, dado = self.fila.get()
            if tipo == "log":
                self.log(dado)
            elif tipo == "estado":
                self._atualizar_estado()
            elif tipo == "rota":
                rota_mudou = True
            elif tipo == "debug":
                self.ver_debug()
            elif tipo == "cfg":
                self._atualizar_cfg()
            elif tipo == "sair":
                self.bot.gravando = False
                self.root.destroy()
                return
            elif tipo == "minigame":
                self.root.deiconify()
                self.root.lift()
                self.lbl_estado.config(text="⚠ Minigame! Resolva e aperte F8", fg=VERMELHO)
        if rota_mudou:
            self._atualizar_rota()
        self.root.after(100, self._processar_fila)

    # ================================================================ teclas
    def _iniciar_teclas(self):
        from pynput import keyboard
        K = keyboard.Key
        acoes = {K.f2: self.bot.marcar_ponto,
                 K.f3: self.bot.marcar_recurso,
                 K.f4: lambda: self.fila.put(("debug", None)),
                 K.f5: lambda: self.bot.capturar_modelo("cooldown"),
                 K.f6: lambda: self.bot.capturar_modelo("pronto"),
                 K.f7: self.bot.alternar_gravacao,
                 K.f8: self.bot.alternar,
                 K.f9: self.bot.calibrar_centro,
                 K.f10: self.bot.calibrar_tile}
        ctrl = {"on": False}

        def ao_apertar(key):
            if key in (K.ctrl_l, K.ctrl_r):
                ctrl["on"] = True
                return
            if key == K.f12:
                self.bot.ligado.clear()
                self.fila.put(("sair", None))
                return False
            fn = acoes.get(key)
            # Ctrl+F feito por você durante a gravação = grava o recurso
            if fn is None and ctrl["on"] and self.bot.gravando \
                    and getattr(key, "vk", None) == 0x46:
                fn = self.bot.marcar_recurso
            if fn:
                try:
                    fn()
                except Exception as e:
                    self.fila.put(("log", f"Erro: {e}"))
                self.fila.put(("estado", None))
                self.fila.put(("cfg", None))

        def ao_soltar(key):
            if key in (K.ctrl_l, K.ctrl_r):
                ctrl["on"] = False

        self.teclas = keyboard.Listener(on_press=ao_apertar, on_release=ao_soltar)
        self.teclas.daemon = True
        self.teclas.start()


def main():
    if sys.platform != "win32":
        print("Este bot só funciona no Windows.")
        return
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
