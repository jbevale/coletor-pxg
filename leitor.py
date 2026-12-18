"""
Leitor das coordenadas que o PokeXGames mostra em cima do minimapa, ex: (4188, 3904, 7).

Não usa OCR pronto: o bot APRENDE a fonte do jogo. Você mostra a coordenada na tela,
digita o que está escrito e ele guarda o desenho de cada símbolo. Depois de ver todos
os dígitos de 0 a 9, ele passa a ler sozinho.
"""

import os
import re

import cv2
import numpy as np

LIMIAR_BRANCO = 165       # o texto da coordenada é branco
SATURACAO_MAX = 45        # e sem cor (diferença entre canais)
TAM_NORMAL = (10, 14)     # tamanho padrão para comparar símbolos (largura, altura)
DIST_MAXIMA = 0.30        # acima disso o símbolo é considerado desconhecido

NOMES = {"(": "abre", ")": "fecha", ",": "virgula"}
CHARS = {v: k for k, v in NOMES.items()}


def _cod(c):
    return NOMES.get(c, c)


class LeitorCoord:
    def __init__(self, pasta):
        self.pasta = pasta
        os.makedirs(pasta, exist_ok=True)
        self.modelos = {}   # símbolo -> lista de (imagem normalizada, largura, altura)
        self.recarregar()

    # ------------------------------------------------------------ modelos
    def recarregar(self):
        self.modelos = {}
        for nome in os.listdir(self.pasta):
            if not nome.endswith(".png"):
                continue
            cod = nome.split("_")[0]
            ch = CHARS.get(cod, cod)
            img = cv2.imread(os.path.join(self.pasta, nome), cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            b = (img > 127).astype(np.uint8)
            self.modelos.setdefault(ch, []).append(self._normal(b))

    def digitos_conhecidos(self):
        return sorted(c for c in self.modelos if c.isdigit())

    def digitos_faltando(self):
        return [d for d in "0123456789" if d not in self.modelos]

    def pronto(self):
        return not self.digitos_faltando()

    # ------------------------------------------------------------ imagem
    @staticmethod
    def binario(img):
        a = img.astype(int)
        claro = a.min(axis=2) > LIMIAR_BRANCO
        cinza = (a.max(axis=2) - a.min(axis=2)) < SATURACAO_MAX
        b = (claro & cinza).astype(np.uint8)
        # liga pedacinhos do mesmo traço (só na vertical, para não grudar símbolos)
        return cv2.morphologyEx(b, cv2.MORPH_CLOSE, np.ones((3, 1), np.uint8))

    @staticmethod
    def _normal(b):
        h, w = b.shape
        n = cv2.resize(b.astype(np.float32), TAM_NORMAL, interpolation=cv2.INTER_AREA)
        return n, w, h

    @staticmethod
    def segmentos(b):
        """Caixas (x, y, w, h) de cada símbolo, da esquerda para a direita."""
        n, lab, stats, _ = cv2.connectedComponentsWithStats(b, connectivity=8)
        if n <= 1:
            return []
        # fica só com o que está na linha do texto (descarta pontos soltos do mapa)
        grandes = [stats[i] for i in range(1, n) if stats[i][4] >= 3]
        if not grandes:
            return []
        altura = max(c[3] for c in grandes)
        topo = min(c[1] for c in grandes if c[3] >= altura * 0.6)
        base = max(c[1] + c[3] for c in grandes if c[3] >= altura * 0.6)
        limpo = np.zeros_like(b)
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if y >= topo - 2 and y + h <= base + 3:
                limpo[lab == i] = 1
        # separa símbolos pelas colunas vazias entre eles
        colunas = limpo.sum(axis=0) > 0
        caixas, x = [], 0
        while x < len(colunas):
            if colunas[x]:
                x0 = x
                while x < len(colunas) and colunas[x]:
                    x += 1
                linhas = np.where(limpo[:, x0:x].sum(axis=1) > 0)[0]
                caixas.append((x0, int(linhas[0]), x - x0, int(linhas[-1] - linhas[0] + 1)))
            else:
                x += 1
        return caixas

    # ------------------------------------------------------------ ler / ensinar
    def _classificar(self, b):
        n, w, h = self._normal(b)
        melhor, ch_melhor = 9.0, "?"
        for ch, lista in self.modelos.items():
            for m, mw, mh in lista:
                d = float(np.abs(n - m).mean()) + 0.04 * (abs(w - mw) + abs(h - mh))
                if d < melhor:
                    melhor, ch_melhor = d, ch
        return ch_melhor if melhor <= DIST_MAXIMA else "?"

    def texto(self, recorte):
        b = self.binario(recorte)
        return "".join(self._classificar(b[y:y + h, x:x + w])
                       for x, y, w, h in self.segmentos(b))

    def ler(self, recorte):
        """Devolve (x, y, andar) ou None se não conseguiu ler com certeza."""
        t = self.texto(recorte)
        m = re.search(r"(\d{3,5}),(\d{3,5}),(\d{1,2})", t)
        if not m:
            return None
        return tuple(int(v) for v in m.groups())

    def ensinar(self, recorte, digitado):
        """Guarda o desenho de cada símbolo. Devolve (ok, mensagem)."""
        chars = [c for c in digitado if not c.isspace()]
        if not chars or any(c not in "0123456789(),"for c in chars):
            return False, "Digite só o que aparece, ex: (4188, 3904, 7)"
        b = self.binario(recorte)
        segs = self.segmentos(b)
        if len(segs) != len(chars):
            return False, (f"Enxerguei {len(segs)} símbolos, mas você digitou {len(chars)}. "
                           "Confira a calibração da posição das coordenadas, ou ande um pouco "
                           "(o fundo do minimapa atrapalha às vezes) e tente de novo.")
        novos = 0
        for ch, (x, y, w, h) in zip(chars, segs):
            if ch in self.modelos and len(self.modelos[ch]) >= 3:
                continue
            k = len(self.modelos.get(ch, []))
            cv2.imwrite(os.path.join(self.pasta, f"{_cod(ch)}_{k}.png"),
                        b[y:y + h, x:x + w] * 255)
            novos += 1
        self.recarregar()
        falta = self.digitos_faltando()
        msg = f"Aprendi {novos} símbolos novos."
        msg += (f" Ainda faltam os dígitos: {' '.join(falta)} — ande até uma coordenada "
                "que tenha eles e ensine de novo." if falta else " Já sei ler todos os dígitos!")
        return True, msg
