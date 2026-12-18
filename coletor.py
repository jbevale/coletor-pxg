"""
Coletor automático de arbustos - PokeXGames (Windows)
=====================================================

O bot olha a tela, acha os arbustos PRONTOS (ignora os em cooldown), anda até
o tile do lado do arbusto, vira para ele, põe o mouse em cima e aperta Ctrl+F.
Depois confere se o arbusto foi coletado e vai para o próximo mais perto.

PRIMEIRA VEZ (calibrar, só precisa fazer uma vez):
  F9  -> com o mouse no MEIO do seu personagem (no tile onde ele está)
  F10 -> com o mouse no meio do tile logo à DIREITA do personagem
         (isso mede o tamanho do tile; fica salvo em config.json)

MODELOS (recomendado, deixa a detecção bem mais precisa):
  F6  -> com o mouse em cima de um arbusto PRONTO: salva como modelo
  F5  -> com o mouse em cima de um arbusto em COOLDOWN: salva como modelo
  (já vêm alguns modelos na pasta "modelos", feitos das suas prints)

USO:
  F8  -> liga / pausa o coletor
  F4  -> salva debug.png mostrando o que o bot está enxergando
  F12 -> fecha o programa

Se você trocar para outra janela, o bot congela até você voltar para o jogo.

Requisitos: pip install pynput opencv-python numpy mss
"""

import ctypes
import json
import math
import os
import sys
import threading
import time

import cv2
import numpy as np

from leitor import LeitorCoord

AQUI = os.path.dirname(os.path.abspath(__file__))
PASTA_MODELOS = os.path.join(AQUI, "modelos")
ARQ_CONFIG = os.path.join(AQUI, "config.json")
ARQ_MINIGAME = os.path.join(PASTA_MODELOS, "minigame_onde_esta.png")
PASTA_DIGITOS = os.path.join(PASTA_MODELOS, "digitos")
PASTA_ROTAS = os.path.join(AQUI, "rotas")
ARQ_ROTA_ATUAL = os.path.join(PASTA_ROTAS, "rota_atual.json")

# ------------------------------------------------------------------ ajustes
TITULO_JANELA = "PokeXGames"
LIMIAR_PRONTO = 0.72       # 0..1: mais alto = mais exigente para achar arbusto
LIMITE_MARROM = 0.10       # % de pixels marrons acima disso = arbusto em cooldown
MARGEM_COOLDOWN = 0.03     # se parecer mais com cooldown do que com pronto, ignora
ESCALAS = [0.9, 1.0, 1.1]  # tamanhos testados para os modelos padrão
RAIO_TILES_X = 8           # até quantos tiles para os lados ele procura
RAIO_TILES_Y = 5           # até quantos tiles para cima/baixo
TEMPO_POR_TILE = 0.28      # segundos que o personagem leva para andar 1 tile
TEMPO_COLETA = 2.3         # espera depois do Ctrl+F
ESPERA_SEM_ARBUSTO = 3.0   # se não achar nada, espera isso e procura de novo
IGNORAR_FALHA_POR = 90     # segundos que um arbusto que falhou fica ignorado
AVISAR_MINIGAME = True     # pausa e toca um aviso quando aparece o "Onde está...?"
# --- rota (waypoints)
GRAVAR_AUTO = True         # grava um ponto sozinho a cada PASSO_GRAVACAO tiles andados
PASSO_GRAVACAO = 4
PULAR_COOLDOWN = True      # na rota, nem tenta coletar se o arbusto parecer em cooldown
ESPERA_ENTRE_VOLTAS = 5.0  # pausa no fim de cada volta da rota
# --------------------------------------------------------------------------

DIRS = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}


# ============================================================ DETECÇÃO
def carregar_modelos():
    prontos, cooldowns = [], []
    if not os.path.isdir(PASTA_MODELOS):
        os.makedirs(PASTA_MODELOS)
    for nome in sorted(os.listdir(PASTA_MODELOS)):
        if not nome.lower().endswith(".png"):
            continue
        img = cv2.imread(os.path.join(PASTA_MODELOS, nome))
        if img is None:
            continue
        # modelos que você captura com F5/F6 já estão no tamanho certo
        escalas = [1.0] if nome.startswith(("pronto_cap", "cooldown_cap")) else ESCALAS
        lista = prontos if nome.startswith("pronto") else cooldowns
        for e in escalas:
            t = img if e == 1.0 else cv2.resize(img, None, fx=e, fy=e,
                                                interpolation=cv2.INTER_AREA)
            lista.append(t)
    return prontos, cooldowns


def _melhor_no_ponto(img, modelos, x, y):
    """Maior semelhança de qualquer modelo centrado perto de (x, y)."""
    melhor = -1.0
    for t in modelos:
        th, tw = t.shape[:2]
        x0, y0 = int(x - tw / 2) - 6, int(y - th / 2) - 6
        x1, y1 = x0 + tw + 12, y0 + th + 12
        if x0 < 0 or y0 < 0 or x1 > img.shape[1] or y1 > img.shape[0]:
            continue
        r = cv2.matchTemplate(img[y0:y1, x0:x1], t, cv2.TM_CCOEFF_NORMED)
        melhor = max(melhor, float(r.max()))
    return melhor


def _mascara_amarela(img):
    a = img.astype(int)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    return (((r > 200) & (g > 170) & (b < 120)) * 255).astype(np.uint8)


def tem_minigame(img, modelo_mascara):
    """True se o texto amarelo "Onde está" do minigame estiver na tela."""
    if modelo_mascara is None:
        return False
    m = _mascara_amarela(img)
    if m.shape[0] < modelo_mascara.shape[0] or m.shape[1] < modelo_mascara.shape[1]:
        return False
    return float(cv2.matchTemplate(m, modelo_mascara, cv2.TM_CCOEFF_NORMED).max()) > 0.6


def _marrom(img, x, y, tile):
    """Fração de pixels marrons no meio do arbusto (cooldown tem muito marrom)."""
    m = int(tile * 0.3)
    p = img[max(0, int(y) - m):int(y) + m, max(0, int(x) - m):int(x) + m].astype(int)
    if p.size == 0:
        return 0.0
    b, g, r = p[..., 0], p[..., 1], p[..., 2]
    return float(((r > g * 0.85) & (r > 50)).mean())


def detectar(img, prontos, cooldowns, centro, tile):
    """
    img: imagem BGR da área do jogo. centro: (x, y) do personagem na imagem.
    Devolve lista de dicts {tile:(tx,ty), px, py, nota} só com arbustos prontos,
    e outra lista com os que parecem estar em cooldown (para o debug).
    """
    cx, cy = centro
    x0 = max(0, int(cx - (RAIO_TILES_X + 0.5) * tile))
    y0 = max(0, int(cy - (RAIO_TILES_Y + 0.5) * tile))
    x1 = min(img.shape[1], int(cx + (RAIO_TILES_X + 0.5) * tile))
    y1 = min(img.shape[0], int(cy + (RAIO_TILES_Y + 0.5) * tile))
    roi = img[y0:y1, x0:x1]

    achados = []
    for t in prontos:
        th, tw = t.shape[:2]
        if th >= roi.shape[0] or tw >= roi.shape[1]:
            continue
        r = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(r >= LIMIAR_PRONTO)
        for yy, xx in zip(ys, xs):
            achados.append((float(r[yy, xx]), x0 + xx + tw / 2, y0 + yy + th / 2))

    # tira repetidos: fica com o melhor de cada lugar
    achados.sort(reverse=True)
    mantidos = []
    for nota, px, py in achados:
        if all(math.hypot(px - mx, py - my) > tile * 0.6 for _, mx, my in mantidos):
            mantidos.append((nota, px, py))

    prontos_ok, em_cooldown = [], []
    for nota, px, py in mantidos:
        tx, ty = round((px - cx) / tile), round((py - cy) / tile)
        if (tx, ty) == (0, 0):
            continue
        item = {"tile": (tx, ty), "px": px, "py": py, "nota": nota}
        nota_cd = _melhor_no_ponto(img, cooldowns, px, py) if cooldowns else -1
        if nota_cd > nota + MARGEM_COOLDOWN or _marrom(img, px, py, tile) > LIMITE_MARROM:
            em_cooldown.append(item)
        else:
            prontos_ok.append(item)
    return prontos_ok, em_cooldown


def desenhar_debug(img, prontos, cooldown, centro, tile, caminho):
    out = img.copy()
    cx, cy = map(int, centro)
    cv2.rectangle(out, (int(cx - tile / 2), int(cy - tile / 2)),
                  (int(cx + tile / 2), int(cy + tile / 2)), (255, 128, 0), 2)
    for lista, cor in ((prontos, (0, 255, 0)), (cooldown, (0, 0, 255))):
        for b in lista:
            x, y = int(b["px"]), int(b["py"])
            cv2.rectangle(out, (int(x - tile / 2), int(y - tile / 2)),
                          (int(x + tile / 2), int(y + tile / 2)), cor, 2)
            cv2.putText(out, f"{b['nota']:.2f}", (x - 18, y + 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, cor, 1)
    cv2.imwrite(caminho, out)


# ============================================================ WINDOWS
if sys.platform == "win32":
    import ctypes.wintypes as wt

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()

    import mss
    from pynput import keyboard, mouse

    user32 = ctypes.windll.user32

    def achar_janela():
        achada = []

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def enum(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if TITULO_JANELA.lower() in buf.value.lower():
                    achada.append(hwnd)
                    return False
            return True

        user32.EnumWindows(enum, 0)
        return achada[0] if achada else None

    def area_cliente(hwnd):
        r = wt.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(r))
        p = wt.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(p))
        return p.x, p.y, r.right, r.bottom

    # ---- envio de teclado/mouse (SendInput com scan codes)
    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                    ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("u", _U)]

    TECLAS = {"up": (0x48, True), "down": (0x50, True), "left": (0x4B, True),
              "right": (0x4D, True), "ctrl": (0x1D, False), "f": (0x21, False)}

    def _tecla(nome, soltar=False):
        scan, ext = TECLAS[nome]
        flags = 0x8 | (0x1 if ext else 0) | (0x2 if soltar else 0)
        i = INPUT(type=1)
        i.u.ki = KEYBDINPUT(0, scan, flags, 0, None)
        user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))

    def apertar(nome):
        _tecla(nome)
        time.sleep(0.03)
        _tecla(nome, True)

    def ctrl_f():
        _tecla("ctrl")
        time.sleep(0.03)
        apertar("f")
        time.sleep(0.03)
        _tecla("ctrl", True)

    def mover_mouse(x, y):
        user32.SetCursorPos(int(x), int(y))

    def clicar():
        for f in (0x2, 0x4):
            i = INPUT(type=0)
            i.u.mi = MOUSEINPUT(0, 0, 0, f, 0, None)
            user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))
            time.sleep(0.02)


# ============================================================ BOT
class Coletor:
    def __init__(self):
        self.hwnd = achar_janela()
        self.cfg = self._ler_config()
        self.prontos, self.cooldowns = carregar_modelos()
        self.ligado = threading.Event()
        self.local = threading.local()
        self.pos = [0, 0]           # posição estimada (em tiles) desde que ligou
        self.ignorados = {}         # (x, y) absoluto -> até quando ignorar
        self.coletados = 0
        self.falhas = 0
        self.inicio = None
        self.thread = None
        self.minigame = None
        if os.path.exists(ARQ_MINIGAME):
            self.minigame = _mascara_amarela(cv2.imread(ARQ_MINIGAME))
        self.ao_log = print            # a interface troca isso
        self.ao_estado = lambda: None  # avisado quando liga/pausa
        self.ao_minigame = lambda: None
        self.ao_rota = lambda: None     # avisado quando a rota muda
        # rota
        self.modo = "livre"             # "livre" ou "rota"
        self.leitor = LeitorCoord(PASTA_DIGITOS)
        self.rota = []
        self.gravando = False
        self.trava_rota = threading.Lock()
        self.ultima_pos = None
        self.passo_atual = None
        self.voltas = 0
        os.makedirs(PASTA_ROTAS, exist_ok=True)
        if os.path.exists(ARQ_ROTA_ATUAL):
            self.abrir_rota(ARQ_ROTA_ATUAL, avisar=False)

    # ---------- config / calibração
    def _ler_config(self):
        if os.path.exists(ARQ_CONFIG):
            with open(ARQ_CONFIG, encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _salvar_config(self):
        with open(ARQ_CONFIG, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, indent=1)

    def calibrado(self):
        return "centro" in self.cfg and "tile" in self.cfg

    def _mouse_rel(self):
        x, y = mouse.Controller().position
        ox, oy, _, _ = area_cliente(self.hwnd)
        return x - ox, y - oy

    def calibrar_centro(self):
        if not self._janela_ok():
            return
        self.cfg["centro"] = list(self._mouse_rel())
        self._salvar_config()
        self.ao_log(f"Centro do personagem salvo: {self.cfg['centro']}")

    def calibrar_tile(self):
        if not self._janela_ok() or "centro" not in self.cfg:
            self.ao_log("Faça o F9 (centro do personagem) primeiro.")
            return
        x, y = self._mouse_rel()
        tile = abs(x - self.cfg["centro"][0])
        if tile < 20:
            self.ao_log("Tamanho de tile estranho; ponha o mouse no tile da DIREITA e tente de novo.")
            return
        self.cfg["tile"] = tile
        self._salvar_config()
        self.ao_log(f"Tamanho do tile salvo: {tile}px. Calibração pronta!")

    def capturar_modelo(self, tipo):
        if not self._janela_ok() or not self.calibrado():
            self.ao_log("Calibre primeiro (F9 e F10).")
            return
        img = self.tela()
        x, y = self._mouse_rel()
        meio = int(self.cfg["tile"] * 0.35)
        rec = img[int(y - meio):int(y + meio), int(x - meio):int(x + meio)]
        nome = f"{tipo}_cap_{int(time.time())}.png"
        cv2.imwrite(os.path.join(PASTA_MODELOS, nome), rec)
        self.prontos, self.cooldowns = carregar_modelos()
        self.ao_log(f"Modelo salvo: modelos/{nome}")

    # ---------- tela
    def _janela_ok(self):
        if not self.hwnd or not user32.IsWindow(self.hwnd):
            self.hwnd = achar_janela()
        if not self.hwnd:
            self.ao_log(f"Não achei a janela '{TITULO_JANELA}'.")
            return False
        return True

    def tela(self):
        if not hasattr(self.local, "sct"):
            self.local.sct = mss.mss()
        x, y, w, h = area_cliente(self.hwnd)
        shot = self.local.sct.grab({"left": x, "top": y, "width": w, "height": h})
        return np.ascontiguousarray(np.array(shot)[:, :, :3])

    def em_foco(self):
        return user32.GetForegroundWindow() == self.hwnd

    def ver(self):
        return detectar(self.tela(), self.prontos, self.cooldowns,
                        self.cfg["centro"], self.cfg["tile"])

    def salvar_debug(self):
        if not self._janela_ok() or not self.calibrado():
            self.ao_log("Calibre primeiro (F9 e F10).")
            return
        img = self.tela()
        p, c = detectar(img, self.prontos, self.cooldowns,
                        self.cfg["centro"], self.cfg["tile"])
        caminho = os.path.join(AQUI, "debug.png")
        desenhar_debug(img, p, c, self.cfg["centro"], self.cfg["tile"], caminho)
        self.ao_log(f"debug.png salvo: {len(p)} prontos (verde), {len(c)} em cooldown (vermelho).")

    # ---------- ações no jogo
    def tela_xy(self, tx, ty):
        ox, oy, _, _ = area_cliente(self.hwnd)
        cx, cy = self.cfg["centro"]
        t = self.cfg["tile"]
        return ox + cx + tx * t, oy + cy + ty * t

    def esperar(self, s):
        fim = time.time() + s
        while time.time() < fim:
            if not self.ligado.is_set():
                return False
            if not self.em_foco():
                while self.ligado.is_set() and not self.em_foco():
                    time.sleep(0.2)
                fim = time.time() + s
            time.sleep(0.03)
        return self.ligado.is_set()

    def ignorar(self, rel):
        self.falhas += 1
        chave = (self.pos[0] + rel[0], self.pos[1] + rel[1])
        self.ignorados[chave] = time.time() + IGNORAR_FALHA_POR

    def ignorado(self, rel):
        chave = (self.pos[0] + rel[0], self.pos[1] + rel[1])
        return self.ignorados.get(chave, 0) > time.time()

    def arbusto_em(self, rel):
        prontos, _ = self.ver()
        return any(b["tile"] == rel for b in prontos)

    # ---------- laço principal
    def alternar(self):
        if self.ligado.is_set():
            self.ligado.clear()
            self.ao_log(f"⏸ Pausado. Coletados nesta sessão: {self.coletados}")
            self.ao_estado()
            return
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3)
        if not self._janela_ok():
            return
        if not self.calibrado():
            self.ao_log("Calibre primeiro: F9 no personagem, F10 no tile à direita dele.")
            return
        if self.gravando:
            self.ao_log("Termine a gravação da rota (F7) antes de ligar.")
            return
        if self.modo == "livre" and not self.prontos:
            self.ao_log("Nenhum modelo de arbusto pronto na pasta 'modelos'. Use F6.")
            return
        if self.modo == "rota":
            if not self.rota:
                self.ao_log("A rota está vazia. Grave uma rota primeiro (F7).")
                return
            if not self.coord_ok():
                return
        user32.SetForegroundWindow(self.hwnd)
        self.ligado.set()
        alvo = self._laco_rota if self.modo == "rota" else self._laco
        self.thread = threading.Thread(target=alvo, daemon=True)
        if self.inicio is None:
            self.inicio = time.time()
        self.thread.start()
        self.ao_log(f"▶ Coletor ligado no modo {self.modo.upper()}. F8 pausa, F12 sai.")
        self.ao_estado()

    def _laco(self):
        avisou = False
        while self.ligado.is_set():
            if not self.esperar(0.05):
                return
            img = self.tela()
            if self.checar_minigame(img):
                return
            prontos, _ = detectar(img, self.prontos, self.cooldowns,
                                  self.cfg["centro"], self.cfg["tile"])
            alvos = [b for b in prontos if not self.ignorado(b["tile"])]
            if not alvos:
                if not avisou:
                    self.ao_log("  nenhum arbusto pronto à vista, esperando...")
                    avisou = True
                if not self.esperar(ESPERA_SEM_ARBUSTO):
                    return
                continue
            avisou = False
            ocupados = {b["tile"] for b in prontos}
            alvos.sort(key=lambda b: abs(b["tile"][0]) + abs(b["tile"][1]))
            self._coletar(alvos[0], ocupados)

    def _coletar(self, alvo, ocupados):
        bx, by = alvo["tile"]
        # tiles em volta do arbusto onde dá para ficar de frente para ele
        lados = [(bx - d[0], by - d[1]) for d in DIRS]
        lados = [l for l in lados if l not in ocupados]
        lados.sort(key=lambda l: abs(l[0]) + abs(l[1]))

        if not lados:
            self.ignorar(alvo["tile"])
            return
        lx, ly = lados[0]
        if (lx, ly) != (0, 0):
            mover_mouse(*self.tela_xy(lx, ly))
            time.sleep(0.03)
            clicar()
            if not self.esperar(TEMPO_POR_TILE * (abs(lx) + abs(ly)) + 0.15):
                return
        # confere: o arbusto tem que estar agora colado no personagem
        d = (bx - lx, by - ly)
        chegou = False
        for _ in range(10):
            if self.arbusto_em(d):
                chegou = True
                break
            if not self.esperar(0.15):
                return
        if not chegou:
            # caminho bloqueado (árvore, pokémon...): pula esse arbusto por um tempo
            self.ao_log(f"  não consegui chegar no arbusto {alvo['tile']}, pulando")
            self.ignorar(alvo["tile"])
            return

        self.pos[0] += lx
        self.pos[1] += ly
        apertar(DIRS[d])                      # vira de frente para o arbusto
        if not self.esperar(0.12):
            return
        mover_mouse(*self.tela_xy(*d))
        time.sleep(0.05)
        ctrl_f()
        if not self.esperar(TEMPO_COLETA):
            return
        if self.arbusto_em(d):
            self.ao_log("  arbusto continua pronto: coleta falhou, vou pular ele por um tempo")
            self.ignorar(d)
        else:
            self.coletados += 1
            self.ao_log(f"  ✔ coletado ({self.coletados})")


    # ---------- minigame
    def checar_minigame(self, img=None):
        """Se o minigame estiver na tela: pausa, apita e avisa. Devolve True nesse caso."""
        if not AVISAR_MINIGAME:
            return False
        if img is None:
            img = self.tela()
        if not tem_minigame(img, self.minigame):
            return False
        self.ligado.clear()
        self.ao_log("⚠ Minigame \"Onde está...?\" na tela: coletor pausado. "
                    "Resolva e aperte F8 para continuar.")
        try:
            import winsound
            for _ in range(3):
                winsound.Beep(1000, 250)
        except Exception:
            pass
        self.ao_estado()
        self.ao_minigame()
        return True

    # ---------- coordenadas
    def calibrar_coord(self):
        if not self._janela_ok():
            return
        self.cfg["coord"] = list(self._mouse_rel())
        self._salvar_config()
        self.ao_log(f"Posição das coordenadas salva: {self.cfg['coord']}")

    def recorte_coord(self, img):
        cx, cy = self.cfg["coord"]
        t = self.cfg.get("tile", 70)
        w, h = int(max(130, t * 2.4)), int(max(22, t * 0.4))
        x0, y0 = max(0, int(cx - w / 2)), max(0, int(cy - h / 2))
        return img[y0:y0 + h, x0:x0 + w]

    def coord_ok(self, avisar=True):
        if "coord" not in self.cfg:
            if avisar:
                self.ao_log("Marque onde ficam as coordenadas (aba Configuração).")
            return False
        if not self.leitor.pronto():
            if avisar:
                self.ao_log("O bot ainda não aprendeu a ler todos os dígitos das coordenadas: "
                            f"faltam {' '.join(self.leitor.digitos_faltando())}.")
            return False
        return True

    def posicao(self):
        """Lê a posição duas vezes seguidas; só aceita se der igual."""
        a = self.leitor.ler(self.recorte_coord(self.tela()))
        time.sleep(0.08)
        b = self.leitor.ler(self.recorte_coord(self.tela()))
        if a and a == b:
            self.ultima_pos = a
            return a
        return None

    def ensinar_coord(self, texto):
        if not self._janela_ok() or "coord" not in self.cfg:
            return False, "Marque a posição das coordenadas primeiro."
        return self.leitor.ensinar(self.recorte_coord(self.tela()), texto)

    def testar_coord(self):
        if not self._janela_ok() or "coord" not in self.cfg:
            return "Marque a posição das coordenadas primeiro.", None
        rec = self.recorte_coord(self.tela())
        b = self.leitor.binario(rec) * 255
        caminho = os.path.join(AQUI, "coord_debug.png")
        cv2.imwrite(caminho, cv2.resize(np.vstack([cv2.cvtColor(rec, cv2.COLOR_BGR2GRAY), b]),
                                        None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST))
        return self.leitor.texto(rec), caminho

    # ---------- gravação da rota
    def _add(self, item):
        with self.trava_rota:
            self.rota.append(item)
        self.salvar_rota(ARQ_ROTA_ATUAL, avisar=False)
        self.ao_rota()

    def alternar_gravacao(self):
        if self.gravando:
            self.gravando = False
            self.salvar_rota(ARQ_ROTA_ATUAL, avisar=False)
            n_c = sum(1 for i in self.rota if i["tipo"] == "coletar")
            self.ao_log(f"■ Gravação parada: {len(self.rota)} passos, {n_c} recursos.")
            self.ao_estado()
            return
        if self.ligado.is_set():
            self.ao_log("Pause o coletor (F8) antes de gravar.")
            return
        if not self._janela_ok() or not self.calibrado() or not self.coord_ok():
            return
        p = self.posicao()
        if not p:
            self.ao_log("Não consegui ler a coordenada agora. Teste a leitura na aba Configuração.")
            return
        self.gravando = True
        if not self.rota:
            self._add({"tipo": "andar", "pos": list(p)})
        self.ao_log(f"● GRAVANDO a partir de {p}. Ande pelo trajeto; para cada recurso, fique "
                    "do lado dele, mouse em cima e Ctrl+F (ou F3). F7 termina.")
        self.ao_estado()
        threading.Thread(target=self._gravar_auto, daemon=True).start()

    def _gravar_auto(self):
        visto = None
        while self.gravando:
            p = self.posicao()
            if p and p != visto:
                ult = next((i for i in reversed(self.rota) if i["tipo"] != "coletar"), None)
                ref = ult["pos"] if ult and ult["tipo"] == "andar" else (ult["para"] if ult else None)
                if visto and p[2] != visto[2]:
                    self._add({"tipo": "andar", "pos": list(visto)})
                    self._add({"tipo": "escada", "de": list(visto), "para": list(p)})
                    self.ao_log(f"  + troca de andar {visto[2]} → {p[2]}")
                elif GRAVAR_AUTO and (ref is None or ref[2] != p[2] or
                                      max(abs(p[0] - ref[0]), abs(p[1] - ref[1])) >= PASSO_GRAVACAO):
                    self._add({"tipo": "andar", "pos": list(p)})
                visto = p
            time.sleep(0.2)

    def marcar_ponto(self):
        if not self.gravando:
            self.ao_log("Comece a gravação (F7) antes de marcar pontos.")
            return
        p = self.posicao()
        if not p:
            self.ao_log("Não consegui ler a coordenada; tente de novo parado.")
            return
        self._add({"tipo": "andar", "pos": list(p)})
        self.ao_log(f"  + ponto {p}")

    def marcar_recurso(self):
        if not self.gravando:
            return
        mx, my = self._mouse_rel()
        cx, cy = self.cfg["centro"]
        t = self.cfg["tile"]
        tx, ty = round((mx - cx) / t), round((my - cy) / t)
        if abs(tx) + abs(ty) != 1:
            self.ao_log("  ✗ Recurso não gravado: fique colado no arbusto (em cima, embaixo ou do "
                        "lado, não na diagonal) e com o mouse em cima dele.")
            return
        p = self.posicao()
        if not p:
            self.ao_log("  ✗ Não consegui ler a coordenada; tente de novo parado.")
            return
        alvo = [p[0] + tx, p[1] + ty, p[2]]
        if any(i["tipo"] == "coletar" and i["alvo"] == alvo for i in self.rota):
            self.ao_log(f"  (recurso {tuple(alvo)} já estava na rota)")
            return
        self._add({"tipo": "coletar", "pos": list(p), "alvo": alvo})
        self.ao_log(f"  + recurso em {tuple(alvo)} (parado em {p})")

    def remover_passo(self, indice):
        with self.trava_rota:
            if 0 <= indice < len(self.rota):
                self.rota.pop(indice)
        self.salvar_rota(ARQ_ROTA_ATUAL, avisar=False)
        self.ao_rota()

    def limpar_rota(self):
        with self.trava_rota:
            self.rota = []
        self.salvar_rota(ARQ_ROTA_ATUAL, avisar=False)
        self.ao_rota()
        self.ao_log("Rota apagada.")

    def salvar_rota(self, caminho, avisar=True):
        with self.trava_rota:
            dados = list(self.rota)
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(dados, f, indent=1)
        if avisar:
            self.ao_log(f"Rota salva em {caminho}")

    def abrir_rota(self, caminho, avisar=True):
        try:
            with open(caminho, encoding="utf-8") as f:
                dados = json.load(f)
        except Exception as e:
            self.ao_log(f"Não consegui abrir a rota: {e}")
            return
        with self.trava_rota:
            self.rota = dados
        if caminho != ARQ_ROTA_ATUAL:
            self.salvar_rota(ARQ_ROTA_ATUAL, avisar=False)
        self.ao_rota()
        if avisar:
            self.ao_log(f"Rota aberta: {len(dados)} passos.")

    @staticmethod
    def descrever(item):
        if item["tipo"] == "andar":
            return f"andar  {tuple(item['pos'])}"
        if item["tipo"] == "coletar":
            return f"coletar {tuple(item['alvo'])}"
        return f"escada {tuple(item['de'])} → andar {item['para'][2]}"

    # ---------- execução da rota
    def _esperar_parar(self, limite=4.0):
        """Espera o personagem parar de andar; devolve a posição final."""
        ultima, fim = None, time.time() + limite
        while time.time() < fim:
            if not self.esperar(0.12):
                return None
            p = self.posicao()
            if p and p == ultima:
                return p
            ultima = p or ultima
        return ultima

    def andar_ate(self, dest):
        dest = tuple(dest)
        sem_progresso, fator = 0, 1.0
        for _ in range(60):
            if not self.ligado.is_set():
                return False
            p = self.posicao()
            if not p:
                if not self.esperar(0.3):
                    return False
                continue
            if p[2] != dest[2]:
                self.ao_log(f"  estou no andar {p[2]}, mas o ponto {dest} é no andar {dest[2]}")
                return False
            dx, dy = dest[0] - p[0], dest[1] - p[1]
            if dx == 0 and dy == 0:
                return True
            lim_x, lim_y = RAIO_TILES_X - 1, RAIO_TILES_Y - 1
            cx = int(max(-lim_x, min(lim_x, round(dx * fator))))
            cy = int(max(-lim_y, min(lim_y, round(dy * fator))))
            if (cx, cy) == (0, 0):
                cx, cy = int(np.sign(dx)), int(np.sign(dy))
            mover_mouse(*self.tela_xy(cx, cy))
            time.sleep(0.03)
            clicar()
            if not self.esperar(TEMPO_POR_TILE * (abs(cx) + abs(cy)) * 0.8):
                return False
            novo = self._esperar_parar()
            if novo == p:
                sem_progresso += 1
                fator = max(0.25, fator / 2)    # tile bloqueado: tenta um passo menor
                if sem_progresso >= 4:
                    self.ao_log(f"  travado em {p}, não consegui chegar em {dest}")
                    return False
            else:
                sem_progresso, fator = 0, 1.0
        return False

    def _trocar_andar(self, item):
        if not self.andar_ate(item["de"]):
            return False
        de, para = item["de"], item["para"]
        dirs = sorted(DIRS, key=lambda d: -(d[0] * (para[0] - de[0]) + d[1] * (para[1] - de[1])))
        for d in dirs:
            apertar(DIRS[d])
            if not self.esperar(0.7):
                return False
            p = self.posicao()
            if p and p[2] == para[2]:
                return True
            if p and p != tuple(de):
                self.andar_ate(de)
        self.ao_log(f"  não achei a escada perto de {tuple(de)}")
        return False

    def _pronto_no_tile(self, d):
        img = self.tela()
        cx, cy = self.cfg["centro"]
        t = self.cfg["tile"]
        px, py = cx + d[0] * t, cy + d[1] * t
        nota = _melhor_no_ponto(img, self.prontos, px, py) if self.prontos else 1.0
        if nota < LIMIAR_PRONTO:
            return False
        nota_cd = _melhor_no_ponto(img, self.cooldowns, px, py) if self.cooldowns else -1
        return not (nota_cd > nota + MARGEM_COOLDOWN or _marrom(img, px, py, t) > LIMITE_MARROM)

    def _coletar_ponto(self, item):
        if not self.andar_ate(item["pos"]):
            self.falhas += 1
            return
        d = (item["alvo"][0] - item["pos"][0], item["alvo"][1] - item["pos"][1])
        if d not in DIRS:
            self.ao_log(f"  recurso {tuple(item['alvo'])} não está colado no ponto; pulando")
            return
        if PULAR_COOLDOWN and self.prontos and not self._pronto_no_tile(d):
            self.ao_log(f"  {tuple(item['alvo'])} em cooldown, pulando")
            return
        apertar(DIRS[d])
        if not self.esperar(0.12):
            return
        mover_mouse(*self.tela_xy(*d))
        time.sleep(0.05)
        ctrl_f()
        if not self.esperar(TEMPO_COLETA):
            return
        if self.prontos and self._pronto_no_tile(d):
            self.falhas += 1
            self.ao_log(f"  coleta em {tuple(item['alvo'])} parece ter falhado")
        else:
            self.coletados += 1
            self.ao_log(f"  ✔ coletado {tuple(item['alvo'])} ({self.coletados})")

    def _inicio_mais_perto(self):
        p = self.posicao()
        if not p:
            return 0
        melhor, idx = None, 0
        for i, it in enumerate(self.rota):
            q = it["de"] if it["tipo"] == "escada" else it["pos"]
            if q[2] != p[2]:
                continue
            dist = abs(q[0] - p[0]) + abs(q[1] - p[1])
            if melhor is None or dist < melhor:
                melhor, idx = dist, i
        return idx

    def _laco_rota(self):
        i = self._inicio_mais_perto()
        self.ao_log(f"  começando pelo passo {i + 1} de {len(self.rota)}")
        while self.ligado.is_set():
            if not self.esperar(0.02) or self.checar_minigame():
                return
            with self.trava_rota:
                if not self.rota:
                    return
                i %= len(self.rota)
                item = dict(self.rota[i])
            self.passo_atual = i
            self.ao_rota()
            if item["tipo"] == "andar":
                if not self.andar_ate(item["pos"]):
                    self.falhas += 1
            elif item["tipo"] == "coletar":
                self._coletar_ponto(item)
            elif item["tipo"] == "escada":
                if not self._trocar_andar(item):
                    self.falhas += 1
            i += 1
            if i >= len(self.rota):
                i = 0
                self.voltas += 1
                self.ao_log(f"— volta {self.voltas} completa")
                if not self.esperar(ESPERA_ENTRE_VOLTAS):
                    return

    # ---------- teclas
    def ao_apertar(self, key):
        acoes = {keyboard.Key.f4: self.salvar_debug,
                 keyboard.Key.f5: lambda: self.capturar_modelo("cooldown"),
                 keyboard.Key.f6: lambda: self.capturar_modelo("pronto"),
                 keyboard.Key.f8: self.alternar,
                 keyboard.Key.f9: self.calibrar_centro,
                 keyboard.Key.f10: self.calibrar_tile}
        if key == keyboard.Key.f12:
            self.ligado.clear()
            self.ao_log(f"Saindo. Coletados nesta sessão: {self.coletados}")
            return False
        if key in acoes:
            try:
                acoes[key]()
            except Exception as e:  # não deixa um erro derrubar o programa
                self.ao_log(f"Erro: {e}")


def main():
    if sys.platform != "win32":
        print("Este bot só funciona no Windows.")
        return
    bot = Coletor()
    print(__doc__.split("Requisitos")[0])
    if bot.calibrado():
        print(f"Calibração carregada: centro {bot.cfg['centro']}, tile {bot.cfg['tile']}px")
    else:
        print(">> Ainda não calibrado: use F9 e F10 antes de ligar.")
    print(f"Modelos: {len(bot.prontos)} de pronto, {len(bot.cooldowns)} de cooldown\n")
    with keyboard.Listener(on_press=bot.ao_apertar) as kl:
        kl.join()


if __name__ == "__main__":
    main()
