# OCTORA

Aplicação web minimalista para baixar vídeos (e, opcionalmente, imagens e legendas) de páginas da internet, com backend em **FastAPI + yt-dlp** e interface em **React + Vite + TypeScript + Tailwind CSS + shadcn/ui**. Você cola o link, o app analisa a mídia, mostra as opções disponíveis e entrega os arquivos direto no navegador, **sem guardar nada em disco de forma permanente**.

| Tela inicial | Tela inicial Clara |
| :---: | :---: |
| ![Tela inicial](docs/home_black.png) | ![Tela inicial Clara](docs/home_white.png) |

| Opções após colar o link | Página Configurações |
| :---: | :---: |
| ![Vídeos](docs/video.png) | ![Configurações](docs/settings.png) |

## Objetivo

Oferecer uma interface limpa e profissional sobre o yt-dlp que também lide bem com casos difíceis: Páginas com **vários vídeos**, sites que exigem *cookie*/*Referer*/*User-Agent* e bloqueios HTTP (403, 429, desafios anti-bot). Quando algo falha, o app mostra **por que** falhou, em vez de só devolver um erro genérico.

## Arquitetura

- **Backend (FastAPI):** Faz 100% do processamento: análise do link, extração, diagnóstico (debug), download, validação e entrega dos arquivos. Tudo por REST (`/debug`, `/download-stream`, `/download`, `/file/{token}`).
- **Frontend (React):** Cuida só da interface e do estado da interface (opções escolhidas, preferências, fila e progresso). Não processa mídia.
- Em produção o `npm run build` gera arquivos estáticos em `app/web/` e o próprio FastAPI os serve (uma única porta, sem CORS). Em desenvolvimento o Vite roda em `:5173` e encaminha as chamadas da API para o FastAPI em `:8000`.

### Camadas do backend

```
rotas (HTTP)  ──►  guards  ──►  serviços (regras)  ──►  yt-dlp / ffmpeg / disco
 debug.py          guards.py     download_job.py  media.py  storage.py  urls.py ...
 download.py       (admissão)    progress.py  limits.py  diagnosis.py  http_diagnostics.py
 files.py
```

- **Rotas** só traduzem HTTP, validam a entrada, chamam um serviço e formatam a resposta.
- **`routes/guards.py`** é a "portaria" comum às rotas que fazem trabalho pesado, limite de requisições por IP → URL pública (anti-SSRF) → espaço em disco. Toda rota nova que aceite uma URL deve passar por `admit()`.
- **`services/download_job.py`** (`DownloadJob`) contém o fluxo de um download, tentar a URL e as fontes alternativas, registrar os arquivos prontos e emitir eventos. Roda em uma *thread*, porque o yt-dlp é bloqueante.
- **`services/progress.py`** converte os *hooks* de progresso do yt-dlp em porcentagem/bytes (soma vídeo + áudio, nunca recua).
- **`services/limits.py`** reúne o limitador de requisições (janela deslizante), as vagas de download simultâneo e o limite de duração.

### Fluxo do `/download-stream` (SSE)

1. A rota admite o pedido (guards), reserva **uma vaga** de download (sem bloquear: se estiver cheio, responde `429`) e inicia o `DownloadJob` em uma thread.
2. O job escreve eventos numa fila (`job.events`) e a rota os transmite ao navegador como Server-Sent Events.
3. Tipos de evento: `summary`, `log`, `progress`, `complete`, `error` e `eof`. **`eof` é sempre o último**, há exatamente um `complete` **ou** um `error` (exceto se o cliente cancelou).
4. Em qualquer desfecho, sucesso, erro, exceção inesperada, cliente que fechou a aba, o job libera a vaga e apaga o cookie temporário e os arquivos parciais (bloco `finally`).
5. O navegador pega cada arquivo em `GET /file/{token}` (uso único, o arquivo é apagado após o envio).

### Decisões de projeto que não são óbvias

- **Anti-SSRF:** Como o servidor busca qualquer URL que o usuário colar, `validate_public_url` recusa `localhost`, redes privadas, *link-local*, *multicast* e IPs reservados (a regra é "o IP precisa ser global", o que também cobre IPv4 embutido em IPv6). A mesma checagem vale para cada imagem e fonte alternativa descobertas dentro de uma página.
- **Vaga não bloqueante:** Esperar por uma vaga seguraria uma thread do servidor por tempo indeterminado, responder `429` é mais barato e deixa o cliente decidir.
- **Duração verificada antes de baixar:** o limite de 4 h é aplicado sobre os metadados (`check_duration`), para não gastar banda e disco com algo que será recusado, vale de novo, depois do download, com o `ffprobe`.
- **Cota de disco só na admissão:** o espaço de `WORK_DIR` é conferido ao aceitar o pedido (resposta `503` se cheio). Não há controle durante o download, por isso `MAX_DOWNLOAD_BYTES` limita cada arquivo.
- **IP do cliente:** o `X-Forwarded-For` só é considerado com `TRUST_PROXY_HEADERS=1` (usa a entrada mais à direita, a que o *seu* proxy anexou). Sem proxy, qualquer cliente poderia forjar o cabeçalho e escapar do limite por IP.
- **Sem estado permanente:** arquivos prontos, limitador e vagas vivem na memória do processo e em `WORK_DIR`.

## Funcionalidades

### Fluxo

- **Tela inicial focada em um único campo:** Cole o link e a análise começa automaticamente.
- **Opções dinâmicas:** Vídeo, áudio e legendas só aparecem depois que a mídia é analisada.
- **Vídeo único ou vários por página:** Detecta todos, remove duplicados e baixa cada um.
- **Qualidade padronizada:** 8K, 4K, 1440p, 1080p, 720p, 480p, 360p, 240p e 144p. A melhor disponível vem pré-selecionada, níveis inexistentes ficam desabilitados e, se o nível exato não existir, o app usa o formato mais próximo abaixo.
- **Áudio em duas opções:** *Baixar vídeo com áudio* (padrão, na melhor qualidade original) ou *Baixar vídeo mudo (sem áudio)*, neste caso o áudio é removido do arquivo final (ffmpeg, sem reencodar o vídeo).
- **Metadados (nome do arquivo)** em **Configurações → Avançado**, logo abaixo do modo debug: `Clássico` (padrão) `Título`, `Básico` `Título - Autor` e `Bonito` `Título - Autor (1080p, h264, site)`. A tela de download não pergunta isso: vale a configuração salva.
- **Legendas:** Quando a mídia tem legendas, um toggle e um seletor de idioma baixam a legenda como `.srt`, em arquivo separado.
- **Imagens como opção separada:** Ignora ícones, logos, capas de vídeo e duplicadas.
- **Validação com ffprobe:** Só entrega arquivos que realmente abrem e têm vídeo (e, quando pedido, sem faixa de áudio).
- **Progresso em tempo real:** Via Server-Sent Events.

### Interface

- Visual preto e branco, com cores só em pontos específicos (ícones, status, foco). Tema **auto / light / dark**. Componentes **shadcn/ui** (bordas suaves, estados de foco definidos, microinterações) e ícones **Lucide**.
- **Tipografia híbrida**, auto-hospedada (sem CDN): **Inter** para textos, títulos, botões e navegação, **IBM Plex Mono** só para informação técnica, campos de URL, log/diagnóstico de debug, resoluções e metadados. Licenças SIL OFL 1.1 em `frontend/public/licenses/`.
- **Serviços Suportados** no topo da tela inicial: Uma pílula que expande no próprio lugar (sem pop-up) explicando que o app aceita todos os sites possíveis e será atualizado quando algum link não for suportado.
- **Página `/settings/`** (ícone de configurações na barra lateral): As abas **Aparência**, **Privacidade**, **Avançado**, **Geral**, **Termos** e **Créditos e Comunidade** aparecem direto na tela, com link para cada uma (`/settings/advanced`, etc.), numa navegação lateral.
- **Modo debug** (`/settings/` → Avançado): Mostra o diagnóstico técnico, status HTTP, bloqueios, tentativas e log completo, logo abaixo do campo do link.
- **Responsivo** (no celular a navegação vira uma barra flutuante), com navegação por teclado e componentes acessíveis (Radix).

### Sobre bloqueios anti-bot

O app **não contorna** desafios do Cloudflare, CAPTCHA, DRM ou login. Ele apenas diagnostica o bloqueio e permite que você informe um cookie/User-Agent de uma sessão **sua**, válida, do seu navegador.

## Estrutura do projeto

```
octora/
├── .github/                     # CI/CD (GitHub Actions)
├── app/                         # Backend (FastAPI)
│   ├── main.py                  # Cria o FastAPI, monta /assets e registra as rotas
│   ├── config.py                # Constantes, limites e caminhos (WORK_DIR, WEB_DIR)
│   ├── routes/
│   │   ├── pages.py             # Entrega o app React em /, /settings/ e /settings/{aba}, /health
│   │   ├── debug.py             # POST /debug  (análise: qualidades, legendas, imagens)
│   │   ├── download.py          # POST /download-stream (SSE)  e  /download
│   │   ├── files.py             # GET /file/{token}  (entrega única + apaga)
│   │   └── guards.py            # Admissão: rate limit, anti-SSRF e cota de disco
│   ├── services/
│   │   ├── download_job.py      # DownloadJob: fluxo completo de um download (thread + eventos)
│   │   ├── progress.py          # Progresso do yt-dlp -> bytes/porcentagem
│   │   ├── limits.py            # RateLimiter, DownloadSlots, check_duration
│   │   └── ...                  # Storage, URLs, Network, Cookies, Profiles, HTTP_Diagnostics,
│   │                            # HTML_Inspector, Qualities, Naming, Images, Media, Diagnosis
│   └── web/                     # Frontend compilado (gerado por `npm run build`, não vai pro git)
├── frontend/                    # Interface (React + Vite + TypeScript)
│   ├── index.html               # Inclui o script que aplica o tema antes de pintar
│   ├── vite.config.ts           # Build -> ../app/web, proxy do dev server, Vitest
│   ├── components.json          # Configuração do shadcn/ui
│   ├── public/                  # Favicon e licenças das fontes
│   └── src/
│       ├── components/ui/       # shadcn/ui: button, input, switch, select, radio-group, badge, label...
│       ├── components/          # AppShell, UrlForm, ServicesNotice, OptionsPanel, DebugPanel...
│       ├── hooks/useDownloader.ts   # fluxo: analisar -> opções -> baixar (SSE)
│       ├── lib/                 # API (REST/SSE), Settings (preferências), Format, DEBUG, Types
│       └── pages/               # HomePage, SettingsPage (6 abas), NotFoundPage
├── tests/                       # Testes do Backend (pytest)
├── docs/
├── Dockerfile                   # Multi-Stage: Node compila o frontend, Python serve tudo
├── docker-compose.yml
├── LICENSE                      # MIT
├── requirements.txt
├── requirements-dev.txt
└── pyproject.toml
```

## Tecnologias

| Camada | Uso |
| --- | --- |
| Python 3.11+ | Linguagem do backend |
| FastAPI + Uvicorn | API REST, SSE, servidor e entrega do frontend |
| yt-dlp (+ curl_cffi) | Extração e download de mídia |
| FFmpeg / ffprobe | Junção de áudio/vídeo, conversão de legendas e validação |
| React 19 + TypeScript | Interface |
| Vite | Build e servidor de desenvolvimento |
| Tailwind CSS v4 | Estilos e tema claro/escuro |
| shadcn/ui (Radix UI) + Lucide React | Componentes e ícones |
| React Router | Rotas `/` e `/settings/*` |
| Inter + IBM Plex Mono (`@fontsource`) | Tipografia auto-hospedada |
| Vitest + Testing Library | Testes do frontend |
| Docker / Docker Compose | Execução e implantação |
| pytest, httpx, ruff | Testes e qualidade do backend |

## Como Rodar

### Com Docker

```bash
docker compose up -d --build
```

Acesse <http://localhost:8000>. A imagem compila o frontend (Node 22) e instala FFmpeg e aria2, não é preciso ter Node na máquina.

### Para desenvolvimento:

```bash
docker compose -f docker-compose.dev.yml up -d --build
```

Acesse <http://localhost:5173>

### Localmente (sem Docker)

Requisitos: Python 3.11+, FFmpeg (com `ffprobe`) no `PATH` e Node 22+ (só para compilar a interface).

```bash
# backend
python3 -m venv venv/
source venv/bin/activate
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..   # gera app/web
uvicorn app.main:app --reload --port 8000          # http://localhost:8000

# desenvolvimento do frontend com recarga automática (em outro terminal)
cd frontend && npm run dev                         # http://localhost:5173 (API encaminhada ao :8000)
```

## Variáveis de ambiente

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `WORK_DIR` | `<pasta temporária do sistema>/octora` | Área temporária de trabalho |
| `WEB_DIR` | `app/web` | Pasta do frontend compilado |
| `PORT` | `8000` | Porta usada no container (`Dockerfile`) |
| `TRUST_PROXY_HEADERS` | desligado | `1` para usar o `X-Forwarded-For` no limite por IP. **Ligue só atrás de um proxy reverso confiável** (Caddy, nginx) |

+Os limites (`MAX_CONCURRENT_DOWNLOADS`=3, `MAX_DOWNLOAD_BYTES`=6 GiB, `MAX_VIDEO_DURATION_SECONDS`=4 h, `MAX_WORK_DIR_BYTES`=10 GiB, `RATE_LIMIT_MAX_REQUESTS`=20 por `RATE_LIMIT_WINDOW_SECONDS`=60) ficam em `app/config.py`.

## Rotas

| Rota | Função |
| --- | --- |
| `GET /` | Tela inicial (app React) |
| `GET /settings/` | Configurações (aba Aparência), `GET /settings/{aba}` abre uma aba direto |
| `GET /health` | Verificação de saúde (`{"status":"ok"}`) |
| `POST /debug` | Análise do link: diagnóstico, níveis de qualidade, legendas e imagens (sem baixar) |
| `POST /download-stream` | Download com progresso (SSE) |
| `POST /download` | Download simples (compatibilidade) |
| `GET /file/{token}` | Entrega o arquivo pronto e o apaga |

## Testes

```bash
# backend (precisa do ffmpeg para os testes de ponta a ponta, sem ele, esses testes são pulados)
python3 -m venv venv/
source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pytest
ruff check . && ruff format --check .

# frontend
cd frontend
npm ci
npm run typecheck
npm test
```

### O que é coberto

- *Backend, unidade:* Anti-SSRF (`test_urls_security.py`), limitador/vagas/duração (`test_limits.py`), progresso (`test_progress.py`), diagnóstico (`test_diagnosis.py`), imagens, qualidades, nomes, cookies etc.
- *Backend, integração* (`test_guards.py`, `test_download_flow.py`): Sobem a API com `TestClient` e um servidor HTTP local servindo um vídeo gerado pelo ffmpeg, o yt-dlp é **real**, baixa vídeo direto, vídeo mudo, página com `<video>`, URL escondida em *script*, erro 404, página vazia e confere que nada sobra em disco. Também cobrem: SSRF nas três rotas, limite de requisições, `503` por cota, `429` por vagas ocupadas, vazamento de vaga, cancelamento e exceção inesperada.
- *Frontend:* fila (`queue.test.ts`), cliente da API/SSE (`api.test.ts`), hook de download, formulário e configurações.

Os testes não acessam a internet: os endereços de loopback só são liberados dentro da suíte (fixture `allow_loopback`).

## Limitações conhecidas

- **Um processo só:** Arquivos prontos, limitador de requisições e vagas ficam na memória. Com mais de um *worker* (`uvicorn --workers N`) ou mais de uma instância, cada um tem seu próprio estado, o `GET /file/{token}` pode cair em outro processo e dar 404. Rode com um único worker (ou troque esse estado por Redis/banco).
- **Limpeza por TTL só acontece quando chega uma requisição** (e na inicialização), num servidor ocioso, arquivos expirados ficam até o próximo acesso.
- **Cota de disco:** É verificada só na admissão, vários downloads simultâneos podem, juntos, passar do limite.
- **SSRF:** O IP é validado antes de a conexão ser feita, mas *DNS rebinding* e redirecionamentos para endereços internos feitos pelo yt-dlp **não** são cobertos. Em produção, restrinja a saída de rede do container (*egress*) para IPs públicos.
- **Entrega única:** `/file/{token}` serve o arquivo uma vez, se a conexão cair no meio, é preciso baixar de novo.
- **Sites que bloqueiam IPs de datacenter** (comum em hospedagem gratuita) podem recusar o servidor mesmo com tudo certo. O app diagnostica o bloqueio, mas não o contorna.
- **Sem runtime JavaScript na imagem Docker:** alguns extratores recentes do yt-dlp precisam de um (por exemplo Deno/Node). Instalar o extra `yt-dlp[default]` e um runtime JS na imagem é recomendado, mas **não foi testado**.
- **A imagem Docker não foi construída no ambiente da revisão** (sem Docker disponível), os testes rodam direto com Python e Node.

## Arquivos temporários e privacidade

O projeto **não grava em uma pasta `downloads`**. Cada arquivo é baixado para `WORK_DIR/ready`, enviado ao navegador uma única vez e removido logo depois, o que não for retirado em 30 minutos é apagado, e sobras de execuções anteriores são limpas na inicialização. Cookies informados ficam em arquivo temporário apenas durante a requisição e **não aparecem nos logs**.

No navegador, só as preferências (tema, modo debug, estilo de nome etc.) são guardadas em `localStorage`, e isso pode ser desligado em Configurações → Privacidade. Referer, User-Agent e cookie nunca vão para o armazenamento permanente: ficam apenas em `sessionStorage` (memória da aba, para valerem ao navegar entre as páginas) e somem ao fechar a aba.

## CI/CD (GitHub Actions)

Os arquivos ficam em `.github/` e rodam sozinhos depois do primeiro `git push`:

| Workflow | Quando roda | O que faz |
| --- | --- | --- |
| `ci.yml` | push na `main` e todo pull request | Backend (Python 3.11 e 3.13): `ruff check`, `ruff format --check` e `pytest` com ffmpeg. Frontend (Node 22): `tsc`, `vitest` e `vite build`. Depois constrói a imagem Docker e faz um *smoke test* (container sobe, `/health` e a interface respondem, `/debug` recusa `127.0.0.1`) |
| `release.yml` | tag `vX.Y.Z` (ex.: `git tag v1.0.0 && git push origin v1.0.0`) | Roda o CI inteiro e, se passar, publica a imagem em `ghcr.io/<usuário>/<repositório>`. Se existir o secret `DEPLOY_HOOK_URL`, chama a *deploy hook* da hospedagem |

## Publicação

O backend precisa executar Python, yt-dlp e FFmpeg, então **o GitHub Pages não serve** (hospeda apenas arquivos estáticos). Use um serviço que rode Docker, apontando para este repositório, com *health check* em `/health`. Consulte os limites atuais do plano antes de publicar: serviços gratuitos costumam hibernar e têm disco efêmero e pouca banda.

## Uso responsável

Baixe apenas conteúdo que você tem direito de baixar e respeite os termos dos sites e as leis de direitos autorais. Este projeto é educacional e não deve ser usado para burlar proteções de acesso.

## Autor e licença

**Octora** foi feito por **Vitor Keller** [GitHub](https://github.com/vitorkeller) · [LinkedIn](https://www.linkedin.com/in/vitorkeller/).

Distribuído sob a [Licença MIT](LICENSE). As fontes [Inter](https://github.com/rsms/inter) (© The Inter Project Authors) e [IBM Plex Mono](https://github.com/IBM/plex) (© IBM Corp.) são distribuídas sob a SIL Open Font License 1.1.
