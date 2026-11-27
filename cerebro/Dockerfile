# Cerebro do Robo Bravus - IA de codigo aberto rodando no SEU servidor (Hugging Face Spaces, gratis)
# Servidor llama.cpp no formato OpenAI. O modelo e baixado na primeira vez que o servidor liga.
FROM ghcr.io/ggml-org/llama.cpp:server

ENV LLAMA_CACHE=/tmp/llama-cache \
    MODELO=Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M

EXPOSE 7860
# SENHA vem dos "Secrets" do Space (Settings > Variables and secrets). Sem ela, qualquer um poderia usar.
ENTRYPOINT ["/bin/sh", "-c", "exec /app/llama-server --host 0.0.0.0 --port 7860 -hf \"$MODELO\" --api-key \"$SENHA\" -c 4096 -np 1 --jinja"]
