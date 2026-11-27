# -*- coding: utf-8 -*-
"""Gera a pasta repertorio/*.json a partir dos arquivos rep_*.py desta pasta.
Uso: python ferramentas/gerar_repertorio.py
Tambem cria variacoes automaticas das perguntas (ex.: 'o que e X' -> 'me explica X', 'significado de X')."""
import os, re, sys, json, importlib.util

AQUI = os.path.dirname(os.path.abspath(__file__))
SAIDA = os.path.join(os.path.dirname(AQUI), "repertorio")
ACOES = {"wave", "happy", "present", "think", "scratch", "sit", "stand", "stretch", "dance", "jump", "look", "point",
         "talk", "water", None}
TROCA = {"drink": "water", "sleep": "think"}   # 'sleep' faria o robo dormir de verdade


def variacoes(p):
    out = [p]
    m = re.match(r"^o que (?:e|sao) (?:o |a |um |uma )?(.+)$", p)
    if m:
        x = m.group(1)
        out += [f"me explica {x}", f"significado de {x}", f"o que significa {x}", f"{x} o que e", f"sabe o que e {x}"]
    m = re.match(r"^como (.+)$", p)
    if m:
        out += [f"me ensina como {m.group(1)}", f"qual a melhor forma de {m.group(1)}", f"dica para {m.group(1)}"]
    m = re.match(r"^qual (?:o|a) (.+)$", p)
    if m:
        out += [f"me fala {m.group(0)}", f"me diz qual e {m.group(1)}"]
    return out


def carregar(caminho):
    spec = importlib.util.spec_from_file_location("rep", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DADOS


def main():
    os.makedirs(SAIDA, exist_ok=True)
    total_a = total_p = 0
    for nome in sorted(os.listdir(AQUI)):
        if not (nome.startswith("rep_") and nome.endswith(".py")):
            continue
        itens = []
        for perguntas, respostas, acao in carregar(os.path.join(AQUI, nome)):
            acao = TROCA.get(acao, acao)
            if acao not in ACOES:
                sys.exit(f"{nome}: acao invalida {acao!r} em {perguntas[0]!r}")
            ps = []
            for p in perguntas:
                for v in variacoes(p.lower().strip()):
                    if v not in ps:
                        ps.append(v)
            item = {"p": ps, "r": respostas}
            if acao:
                item["a"] = acao
            itens.append(item)
            total_a += 1
            total_p += len(ps)
        destino = os.path.join(SAIDA, nome[4:-3] + ".json")
        with open(destino, "w", encoding="utf-8") as f:
            json.dump(itens, f, ensure_ascii=False, indent=0)
        print(f"{destino}: {len(itens)} assuntos")
    print(f"TOTAL: {total_a} assuntos, {total_p} perguntas")


if __name__ == "__main__":
    main()
