# Cérebro próprio do Robô Bravus

O robô já responde sozinho com o conhecimento dele (repertório, o que você ensina, PDFs e internet).
O **cérebro** é opcional: uma IA de código aberto, **sua**, que entra quando ele não sabe a resposta
e deixa a conversa mais natural. Nada de Gemini, nada de empresa de IA.

## Opção 1 — Hugging Face (grátis, na nuvem, não pede CNPJ nem cartão)

1. Crie uma conta em https://huggingface.co (e-mail e senha).
2. Clique em **New Space**:
   - Nome: `bravus-cerebro`
   - SDK: **Docker** → **Blank**
   - Hardware: **CPU basic (free)**
   - Visibilidade: **Public** (a senha protege o uso)
3. No Space, vá em **Files → Add file → Upload files** e envie os arquivos desta pasta:
   `Dockerfile` e `README.md`.
4. Vá em **Settings → Variables and secrets → New secret**:
   - Nome: `SENHA`
   - Valor: uma senha forte que você inventar (anote!)
5. Espere o Space ficar **Running** (a primeira vez demora uns 10 minutos: ele baixa a IA).
6. No robô: botão direito → **Conhecimento e memória → Cérebro próprio**:
   - Endereço: `https://SEU-USUARIO-bravus-cerebro.hf.space/v1`
   - Senha: a mesma do passo 4

**Bom saber:** o plano grátis "dorme" depois de um tempo sem uso. A primeira pergunta depois disso
demora mais (ele acorda). Respostas levam alguns segundos, porque não tem placa de vídeo.

Para trocar a IA, mude a variável `MODELO` (ex.: `Qwen/Qwen2.5-3B-Instruct-GGUF:Q4_K_M`, mais esperta e mais lenta).

## Opção 2 — Ollama no próprio PC (offline)

1. Instale em https://ollama.com
2. No Prompt de Comando: `ollama pull qwen2.5:1.5b`
3. No robô: **Cérebro próprio** → endereço `http://127.0.0.1:11434/v1`, senha em branco, modelo `qwen2.5:1.5b`

No Alpha 01 (i3, 8 GB) funciona, mas fica lento. Use só se quiser algo 100% offline.
