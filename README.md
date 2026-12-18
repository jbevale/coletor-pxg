# Coletor PXG

Bot de coleta de recursos (arbustos) para o PokeXGames, com interface gráfica.

## O que faz

- **Modo livre:** acha na tela os arbustos prontos (ignora os em cooldown), anda até o lado de cada um, vira de frente, põe o mouse em cima e aperta Ctrl+F.
- **Modo rota:** você grava um trajeto (waypoints) e os SQMs dos recursos; o bot repete a rota em voltas, lendo as coordenadas do minimapa para saber onde está.
- Pausa e apita quando aparece o minigame "Onde está...?" para você resolver.

## Instalação (Windows)

1. Instale o Python 3 pelo [python.org](https://www.python.org/downloads/) marcando **"Add python.exe to PATH"**.
2. Dê dois cliques em `instalar.bat`.
3. Dê dois cliques em `iniciar.bat`.

## Primeira configuração (aba Configuração)

1. **Personagem e tile:** marque o meio do personagem (F9) e o meio do tile à direita dele (F10).
2. **Coordenadas (para o modo rota):** marque o texto das coordenadas acima do minimapa e use *Ensinar leitura* digitando o que aparece, até o bot aprender os dígitos de 0 a 9.
3. **Modelos (opcional):** com o mouse em cima de um arbusto pronto aperte F6; em cooldown, F5.

## Atalhos

| Tecla | Ação |
|---|---|
| F8 | Liga / pausa |
| F7 | Começa / termina a gravação da rota |
| F2 | Marca um ponto na rota |
| F3 ou Ctrl+F (gravando) | Grava o recurso embaixo do mouse |
| F4 | Mostra o que o bot está enxergando |
| F5 / F6 | Salva modelo de arbusto em cooldown / pronto |
| F9 / F10 | Calibra personagem / tamanho do tile |
| F12 | Fecha |

## Arquivos locais (não vão para o Git)

`config.json`, `rotas/` e `modelos/digitos/` são criados na sua máquina e guardam calibração, rotas e a fonte aprendida.

## Aviso

Automatizar o jogo pode violar as regras do PokeXGames e levar a banimento da conta. Use por sua conta e risco.
