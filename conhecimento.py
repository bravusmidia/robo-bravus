# -*- coding: utf-8 -*-
"""
Conhecimento do Robo Bravus - responde SEM depender de IA de empresa nenhuma.

Camadas (nesta ordem):
  1. Ensinamentos  - o que o Andrade ensinou ("quando eu perguntar X, responde Y"), salvo no PC e na nuvem
  2. Internet      - clima (Open-Meteo), cotacoes (AwesomeAPI), noticias (G1), Wikipedia
  3. Repertorio    - milhares de perguntas e respostas prontas (pasta repertorio/, vem do GitHub)
  4. Documentos    - PDFs que ele mandou o robo aprender (no PC e no Supabase)
  5. (opcional) Cerebro de IA proprio - tratado no robo_bravus.pyw

Este arquivo nao usa a interface (PySide): pode ser testado sozinho.
"""
import os, re, sys, json, math, time, random, threading, unicodedata, subprocess, collections, difflib, base64
import logging

log = logging.getLogger("bravus")
APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPERTORIO_DIR = os.path.join(APP_DIR, "repertorio")
APRENDIDO_PATH = os.path.join(APP_DIR, "aprendido.json")          # o que ele ensinou (fica no PC)
DOCS_PATH = os.path.join(APP_DIR, "documentos_aprendidos.json")   # trechos dos PDFs (fica no PC)

# ----------------------------------------------------------------------------
# Texto
# ----------------------------------------------------------------------------
GIRIAS = {
    "vc": "voce", "vcs": "voces", "ce": "voce", "oce": "voce", "ta": "esta", "tao": "estao", "to": "estou",
    "pq": "porque", "por que": "porque", "q": "que", "tb": "tambem", "tbm": "tambem", "oque": "o que",
    "qnto": "quanto", "qto": "quanto", "obg": "obrigado", "blz": "beleza", "pra": "para", "pro": "para o",
    "pros": "para os", "pras": "para as", "cade": "onde esta", "tamo": "estamos", "num": "nao", "n": "nao",
    "hj": "hoje", "amanha": "amanha", "msg": "mensagem", "vlw": "valeu", "mt": "muito", "mto": "muito",
    "td": "tudo", "tds": "todos", "ngm": "ninguem", "dps": "depois", "agr": "agora", "fds": "fim de semana",
    "qual e": "qual e", "eh": "e", "ai": "ai", "neh": "ne", "tava": "estava", "tou": "estou",
}
VAZIAS = {"bravus", "bravos", "brabo", "brabos", "bravo", "robo", "robozinho", "ai", "ei", "hey", "porfavor",
          "favor", "por", "me", "mim", "ne", "entao", "tipo", "assim", "um", "uma", "uns", "umas", "o", "a", "os",
          "as", "de", "do", "da", "dos", "das", "e", "em", "no", "na", "nos", "nas", "pois", "la", "aqui", "ja",
          "voce", "sabe", "sabia", "dizer", "diz", "fala", "falar", "conta", "contar", "andrade"}


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^\w\s%$]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return s
    return " ".join(GIRIAS.get(w, w) for w in s.split())


def raiz(w):
    """Raiz bem simples (plural / genero) para 'cliente' casar com 'clientes'."""
    if len(w) <= 3:
        return w
    for fim, novo in (("coes", "cao"), ("soes", "sao"), ("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"),
                      ("ois", "ol"), ("ns", "m"), ("res", "r"), ("zes", "z"), ("ses", "s")):
        if w.endswith(fim) and len(w) > len(fim) + 2:
            return w[: -len(fim)] + novo
    if w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) >= 6:                        # verbos: responder / responda / respondendo -> respond
        for fim in ("ando", "endo", "indo", "ado", "ido", "ar", "er", "ir", "am", "em"):
            if w.endswith(fim) and len(w) - len(fim) >= 4:
                return w[: -len(fim)]
    if len(w) > 4 and w[-1] in "aoe":      # bonito/bonita, cliente, responda
        w = w[:-1]
    return w


def tokens(s, tirar_vazias=True):
    return [raiz(w) for w in norm(s).split() if not (tirar_vazias and w in VAZIAS)]


def frases(texto):
    return [f.strip() for f in re.split(r"(?<=[.!?])\s+", texto or "") if len(f.strip()) > 2]


# ----------------------------------------------------------------------------
# Internet (sem IA): pega JSON / texto com o Python e, se falhar, com o curl do Windows
# ----------------------------------------------------------------------------
def baixar(url, body=None, headers=None, timeout=12):
    import urllib.request, urllib.error
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "RoboBravus/2 (Bravus Midia)")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}")
    except Exception:
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        if sys.platform != "win32" or not os.path.exists(curl):
            raise
        cmd = [curl, "-sSfL", "-m", str(timeout), url]
        for k, v in headers.items():
            cmd += ["-H", f"{k}: {v}"]
        if data is not None:
            cmd += ["--data-binary", "@-"]
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout + 5, creationflags=0x08000000)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "ignore")[-200:])
        return r.stdout


def baixar_json(url, body=None, headers=None, timeout=12):
    return json.loads(baixar(url, body, headers, timeout).decode("utf-8"))


# ----------------------------------------------------------------------------
# Busca inteligente (TF-IDF + parecido de escrita) - roda leve num PC simples
# ----------------------------------------------------------------------------
class Indice:
    def __init__(self):
        self.itens = []          # (texto_normalizado, peso_tokens, dado)
        self.inv = collections.defaultdict(list)
        self.idf = {}

    def montar(self, pares):
        """pares: [(texto_da_pergunta, dado)]"""
        self.itens, self.inv = [], collections.defaultdict(list)
        df = collections.Counter()
        brutos = []
        for texto, dado in pares:
            tk = tokens(texto)
            if not tk:
                tk = tokens(texto, tirar_vazias=False)
            brutos.append((norm(texto), tk, dado))
            df.update(set(tk))
        n = max(len(brutos), 1)
        self.idf = {t: math.log(1 + n / (1 + c)) + 0.3 for t, c in df.items()}
        for i, (tn, tk, dado) in enumerate(brutos):
            vec = collections.Counter(tk)
            peso = {t: q * self.idf[t] for t, q in vec.items()}
            tam = math.sqrt(sum(v * v for v in peso.values())) or 1.0
            self.itens.append((tn, {t: v / tam for t, v in peso.items()}, dado))
            for t in peso:
                self.inv[t].append(i)

    def buscar(self, texto, n=3):
        qn = norm(texto)
        tk = tokens(texto) or tokens(texto, tirar_vazias=False)
        if not tk or not self.itens:
            return []
        vec = collections.Counter(tk)
        padrao = math.log(1 + len(self.itens)) + 0.3     # palavra que nunca apareceu pesa muito
        peso = {t: q * self.idf.get(t, padrao) for t, q in vec.items()}
        tam = math.sqrt(sum(v * v for v in peso.values())) or 1.0
        peso = {t: v / tam for t, v in peso.items()}
        cand = collections.Counter()
        for t, v in peso.items():
            for i in self.inv.get(t, ()):
                cand[i] += v * self.itens[i][1][t]
        total = sum(peso.values()) or 1.0
        melhores = []
        for i, cos in cand.most_common(40):
            tn, vi, _ = self.itens[i]
            letras = difflib.SequenceMatcher(None, qn, tn).ratio()
            cobre = sum(v for t, v in peso.items() if t in vi) / total   # quanto da pergunta foi entendido
            nota = 0.55 * cos + 0.25 * letras + 0.20 * cobre
            if cobre < 0.6:
                nota *= 0.85            # tem palavra importante que eu nao conheco (ex.: "preco do PAO")
            if qn == tn:
                nota = 1.0
            melhores.append((nota, i))
        if not melhores:                                    # nenhuma palavra em comum: tenta pela escrita
            for i, (tn, _, _) in enumerate(self.itens[:3000]):
                r = difflib.SequenceMatcher(None, qn, tn).quick_ratio()
                if r > 0.8:
                    melhores.append((0.6 * difflib.SequenceMatcher(None, qn, tn).ratio(), i))
        melhores.sort(reverse=True)
        vistos, out = set(), []
        for nota, i in melhores:
            dado = self.itens[i][2]
            chave = id(dado)
            if chave in vistos:
                continue
            vistos.add(chave)
            out.append((nota, dado))
            if len(out) >= n:
                break
        return out


class BM25:
    """Busca em trechos de documentos (PDFs)."""
    def __init__(self, trechos):
        self.trechos = trechos
        self.tk = [tokens(t.get("norm") or t.get("trecho", "")) for t in trechos]
        self.df = collections.Counter()
        self.inv = collections.defaultdict(list)
        for i, tk in enumerate(self.tk):
            for t in set(tk):
                self.df[t] += 1
                self.inv[t].append(i)
        self.media = (sum(len(t) for t in self.tk) / len(self.tk)) if self.tk else 1

    def buscar(self, texto, n=3):
        q = set(tokens(texto))
        if not q or not self.trechos:
            return []
        N = len(self.trechos)
        notas = collections.Counter()
        for t in q:
            if t not in self.df:
                continue
            idf = math.log(1 + (N - self.df[t] + 0.5) / (self.df[t] + 0.5))
            for i in self.inv[t]:
                f = self.tk[i].count(t)
                dl = len(self.tk[i])
                notas[i] += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * dl / self.media))
        out = []
        for i, nota in notas.most_common(n):
            cobertos = len(q & set(self.tk[i])) / len(q)
            out.append((nota, cobertos, self.trechos[i]))
        return out


# ----------------------------------------------------------------------------
# Nuvem (Supabase) - so funciona com o codigo do robo (fica no config.json do PC, nunca no GitHub)
# ----------------------------------------------------------------------------
class Nuvem:
    def __init__(self, cfg):
        self.cfg = cfg

    def dados(self):
        cod = (self.cfg.get("nuvem_codigo") or "").strip()
        if not cod:
            return None
        try:
            d = json.loads(base64.urlsafe_b64decode(cod + "=" * (-len(cod) % 4)).decode("utf-8"))
            return d if d.get("u") and d.get("k") and d.get("t") else None
        except Exception:
            return None

    def ativa(self):
        return self.dados() is not None

    def rpc(self, nome, **args):
        d = self.dados()
        if not d:
            raise RuntimeError("nuvem nao configurada")
        args["p_token"] = d["t"]
        url = d["u"].rstrip("/") + "/rest/v1/rpc/" + nome
        return baixar_json(url, args, {"apikey": d["k"], "Authorization": "Bearer " + d["k"]}, timeout=15)

    def em_segundo_plano(self, nome, **args):
        def run():
            try:
                self.rpc(nome, **args)
            except Exception as e:
                log.info("nuvem %s: %s", nome, e)
        if self.ativa():
            threading.Thread(target=run, daemon=True).start()


# ----------------------------------------------------------------------------
# Conhecimento
# ----------------------------------------------------------------------------
CIDADES_FIXAS = {"fortaleza": (-3.7319, -38.5267, "Fortaleza")}
MOEDAS = [(("dolar", "dolares", "usd"), "USD", "dólar"), (("euro", "euros"), "EUR", "euro"),
          (("bitcoin", "btc"), "BTC", "bitcoin"), (("libra", "libras"), "GBP", "libra"),
          (("peso argentino",), "ARS", "peso argentino"), (("iene",), "JPY", "iene")]
NOTICIAS = [(("tecnologia", "tech", "inteligencia artificial"), "tecnologia"), (("economia", "dinheiro", "mercado"), "economia"),
            (("politica",), "politica"), (("mundo", "internacional"), "mundo"), (("ceara", "fortaleza"), "ce/ceara"),
            (("educacao",), "educacao"), (("ciencia", "saude"), "ciencia-e-saude"), (("carro", "carros"), "carros"),
            (("brasil",), "brasil")]
CLIMA_COD = {0: "céu limpo", 1: "poucas nuvens", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina",
             51: "garoa fraca", 53: "garoa", 55: "garoa forte", 61: "chuva fraca", 63: "chuva", 65: "chuva forte",
             66: "chuva congelante", 67: "chuva congelante", 71: "neve fraca", 73: "neve", 75: "neve forte",
             80: "pancadas de chuva fracas", 81: "pancadas de chuva", 82: "pancadas de chuva fortes",
             95: "trovoadas", 96: "trovoadas com granizo", 99: "trovoadas com granizo"}


def _ler_json(path, padrao):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return padrao
    except Exception as e:
        log.warning("arquivo %s com problema: %s", os.path.basename(path), e)
        return padrao


def _salvar_json(path, dado):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dado, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


class Conhecimento:
    FORTE = 0.74      # tem certeza: responde direto, mesmo com IA ligada
    OK = 0.58         # serve como resposta se nao tiver IA

    def __init__(self, cfg):
        self.cfg = cfg
        self.nuvem = Nuvem(cfg)
        self.lock = threading.RLock()
        self.aprendido = _ler_json(APRENDIDO_PATH, {})      # pergunta_norm -> {"p": pergunta, "r": resposta}
        self.ultimo = None                                   # ultimo assunto (para "fala mais")
        self.carregar_repertorio()
        self.carregar_documentos()
        self.montar_ensinamentos()
        threading.Thread(target=self.sincronizar, daemon=True).start()

    # ---------- carregar ----------
    def carregar_repertorio(self):
        self.intencoes = []
        pares = []
        if os.path.isdir(REPERTORIO_DIR):
            for nome in sorted(os.listdir(REPERTORIO_DIR)):
                if not nome.endswith(".json"):
                    continue
                for it in _ler_json(os.path.join(REPERTORIO_DIR, nome), []):
                    if not it.get("p") or not it.get("r"):
                        continue
                    it["_arq"] = nome
                    self.intencoes.append(it)
                    for p in it["p"]:
                        pares.append((p, it))
        self.idx_rep = Indice()
        self.idx_rep.montar(pares)
        log.info("repertorio: %d assuntos, %d perguntas", len(self.intencoes), len(pares))

    def montar_ensinamentos(self):
        with self.lock:
            pares = [(v["p"], {"r": [v["r"]], "p": [v["p"]], "_ens": k}) for k, v in self.aprendido.items()]
            self.idx_ens = Indice()
            self.idx_ens.montar(pares)

    def carregar_documentos(self):
        self.docs = _ler_json(DOCS_PATH, {"fontes": {}, "trechos": []})
        self.bm25 = BM25(self.docs.get("trechos", []))

    def total(self):
        return {"assuntos": len(self.intencoes), "perguntas": len(self.idx_rep.itens),
                "ensinamentos": len(self.aprendido), "documentos": len(self.docs.get("fontes", {})),
                "trechos": len(self.docs.get("trechos", []))}

    def sincronizar(self):
        """Traz da nuvem o que foi ensinado em outro aparelho, e manda para la o que so esta no PC."""
        if not self.nuvem.ativa():
            return
        try:
            lista = self.nuvem.rpc("robo_ensinamentos") or []
            nuvem = {x["pergunta_norm"]: x for x in lista}
            mudou = False
            with self.lock:
                for k, x in nuvem.items():
                    if k not in self.aprendido or self.aprendido[k]["r"] != x["resposta"]:
                        self.aprendido[k] = {"p": x["pergunta"], "r": x["resposta"]}
                        mudou = True
                faltando = [(k, v) for k, v in self.aprendido.items() if k not in nuvem]
            for k, v in faltando:
                self.nuvem.rpc("robo_ensinar", p_pergunta=v["p"], p_pergunta_norm=k, p_resposta=v["r"])
            if mudou:
                _salvar_json(APRENDIDO_PATH, self.aprendido)
                self.montar_ensinamentos()
            log.info("nuvem: %d ensinamentos sincronizados", len(self.aprendido))
        except Exception as e:
            log.info("nuvem: nao sincronizou (%s)", e)

    # ---------- ensinar ----------
    def ensinar(self, pergunta, resposta):
        pergunta, resposta = pergunta.strip(" ,.?!"), resposta.strip()
        if resposta:
            resposta = resposta[0].upper() + resposta[1:]
        k = norm(pergunta)
        if not k or not resposta:
            return False
        with self.lock:
            self.aprendido[k] = {"p": pergunta, "r": resposta}
            _salvar_json(APRENDIDO_PATH, self.aprendido)
            self.montar_ensinamentos()
        self.nuvem.em_segundo_plano("robo_ensinar", p_pergunta=pergunta, p_pergunta_norm=k, p_resposta=resposta)
        return True

    def esquecer(self, pergunta):
        achou = self.idx_ens.buscar(pergunta, 1)
        if not achou or achou[0][0] < 0.6:
            return None
        k = achou[0][1]["_ens"]
        with self.lock:
            v = self.aprendido.pop(k, None)
            _salvar_json(APRENDIDO_PATH, self.aprendido)
            self.montar_ensinamentos()
        self.nuvem.em_segundo_plano("robo_esquecer", p_pergunta_norm=k)
        return v["p"] if v else None

    ENSINO = [
        re.compile(r"^(?:bravus,? )?quando eu (?:te )?(?:perguntar|falar|disser|dizer|pedir)(?: pra voce| para voce)?:? (.+?),? "
                   r"(?:voce )?(?:responde|responda|diga|diz|fala|fale|me responde|me diz|me fala)(?: que)?:? (.+)$", re.I),
        re.compile(r"^(?:bravus,? )?(?:aprende|aprenda|grava|grave|anota|anote|memoriza|memorize|guarda|guarde)(?: isso)?(?: a[ií])?:? "
                   r"(?:que )?(.+?) (?:é|e|eh|são|sao|fica|significa) (.+)$", re.I),
    ]

    def comando_ensino(self, texto):
        """Reconhece 'quando eu perguntar X responde Y', 'aprende que X e Y' e 'esquece X'."""
        t = texto.strip()
        tn = norm(t)
        m = re.match(r"^(?:bravus )?(?:esquece|esqueca|apaga|apague)(?: o que eu te ensinei sobre| a resposta de| sobre| que)? (.+)$", tn)
        if m:
            q = self.esquecer(m.group(1))
            if q:
                return {"reply": f"Pronto, {self.nome()}. Esqueci o que você tinha me ensinado sobre \"{q}\".", "action": "think"}
            return {"reply": f"Não achei nada que você tenha me ensinado sobre isso, {self.nome()}.", "action": "scratch"}
        # usa o texto original (com acento) para guardar bonito
        base = unicodedata.normalize("NFC", t)
        for i, rx in enumerate(self.ENSINO):
            m = rx.match(base) or rx.match(norm(base))
            if not m:
                continue
            perg, resp = m.group(1).strip(), self.para_voce(m.group(2).strip())
            if i == 1:
                assunto = perg
                sujeito = self.para_voce(assunto)
                resp = f"{sujeito[0].upper() + sujeito[1:]} é {resp}"
                nucleo = re.sub(r"^(?:o|a|os|as)\s+", "", assunto, flags=re.I)
                for p in (f"o que é {nucleo}", f"quem é {nucleo}", f"qual é {assunto}", assunto):
                    self.ensinar(p, resp)
                perg = assunto
            else:
                self.ensinar(perg, resp)
            return {"reply": f"Aprendi, {self.nome()}! Quando você falar \"{perg}\", eu respondo: {resp}", "action": "happy"}
        return None

    @staticmethod
    def para_voce(t):
        """'minha esposa' -> 'sua esposa' (o robo fala com ele)."""
        troca = {"minha": "sua", "minhas": "suas", "meu": "seu", "meus": "seus", "eu sou": "você é", "eu tenho": "você tem",
                 "comigo": "com você", "mim": "você", "eu": "você"}
        for a, b in troca.items():
            t = re.sub(r"\b" + a + r"\b", b, t, flags=re.I)
        return t

    # ---------- responder ----------
    def nome(self):
        return self.cfg.get("nome_usuario", "Andrade")

    def _preencher(self, txt):
        from datetime import datetime, timedelta, timezone
        agora = datetime.now(timezone(timedelta(hours=int(self.cfg.get("fuso_horario", -3)))))
        h = agora.hour
        periodo = "bom dia" if 5 <= h < 12 else "boa tarde" if 12 <= h < 18 else "boa noite"
        return (txt.replace("{nome}", self.nome()).replace("{robo}", self.cfg.get("nome_robo", "Bravus"))
                .replace("{periodo}", periodo).replace("{Periodo}", periodo.capitalize())
                .replace("{cidade}", self.cfg.get("cidade", "Fortaleza - CE").split(" - ")[0]))

    def responder(self, texto, ia_ligada=False, internet=True):
        """Devolve {reply, action, origem, nota, contexto} ou None.
        Se nao tiver certeza e a IA estiver ligada, devolve so 'contexto' (para a IA usar)."""
        if not norm(texto):
            return None
        ens = self.comando_ensino(texto)
        if ens:
            ens["origem"] = "ensino"
            return ens

        # 1. o que ele me ensinou
        e = self.idx_ens.buscar(texto, 1)
        if e and e[0][0] >= 0.72:
            return {"reply": self._preencher(e[0][1]["r"][0]), "action": "present", "origem": "ensinamento", "nota": e[0][0]}

        # 2. internet: clima, cotacao, noticias
        if internet:
            try:
                r = self.internet(texto)
                if r:
                    return r
            except Exception as ex:
                log.info("internet: %s", ex)

        # 3. repertorio
        rep = self.idx_rep.buscar(texto, 2)
        if rep:
            nota, it = rep[0]
            # pergunta curta e "papo": com IA ligada so responde se tiver muita certeza
            limite = self.FORTE if ia_ligada else self.OK
            if nota >= limite:
                self.ultimo = it
                resp = it["r"]
                return {"reply": self._preencher(random.choice(resp)), "action": it.get("a") or "present",
                        "origem": "repertorio", "nota": nota}

        # 4. documentos (PDFs)
        trechos = self.buscar_documentos(texto)
        if trechos:
            melhor = trechos[0]
            if not ia_ligada and melhor["cobre"] >= 0.5:
                return {"reply": self.resumo_trecho(texto, melhor), "action": "present", "origem": "documento",
                        "nota": melhor["cobre"], "contexto": trechos}
            if ia_ligada:
                return {"contexto": trechos}

        # 5. Wikipedia para "o que e / quem foi / me fala sobre"
        if internet and not ia_ligada:
            try:
                w = self.wikipedia(texto)
                if w:
                    return w
            except Exception as ex:
                log.info("wikipedia: %s", ex)

        if rep and rep[0][0] >= self.OK - 0.06 and not ia_ligada:
            it = rep[0][1]
            return {"reply": self._preencher(random.choice(it["r"])), "action": it.get("a") or "present",
                    "origem": "repertorio", "nota": rep[0][0]}
        return None

    # ---------- documentos ----------
    def buscar_documentos(self, texto, n=3):
        out = []
        for nota, cobre, t in self.bm25.buscar(texto, n):
            out.append({"fonte": t.get("fonte"), "pagina": t.get("pagina"), "trecho": t.get("trecho"),
                        "nota": nota, "cobre": cobre})
        if not out and self.nuvem.ativa():
            try:
                q = " ".join(w for w in norm(texto).split() if w not in VAZIAS)
                for x in self.nuvem.rpc("robo_buscar", p_texto=q, p_limite=n) or []:
                    tk = set(tokens(x["trecho"]))
                    qq = set(tokens(texto)) or {""}
                    out.append({"fonte": x["fonte"], "pagina": x.get("pagina"), "trecho": x["trecho"],
                                "nota": x.get("nota", 0), "cobre": len(qq & tk) / len(qq)})
            except Exception as e:
                log.info("nuvem busca: %s", e)
        return out

    def resumo_trecho(self, texto, t):
        q = set(tokens(texto))
        fr = frases(t["trecho"]) or [t["trecho"]]
        acertos = [len(q & set(tokens(f))) for f in fr]
        i = max(range(len(fr)), key=lambda j: (acertos[j], -j))
        corpo = fr[i]
        if i + 1 < len(fr) and (acertos[i + 1] > 0 or len(corpo) < 90):   # a frase seguinte costuma completar a ideia
            corpo += " " + fr[i + 1]
        if len(corpo) > 420:
            corpo = corpo[:420].rsplit(" ", 1)[0] + "..."
        fonte = os.path.splitext(t.get("fonte") or "documento")[0]
        return f"No {fonte}" + (f", página {t['pagina']}" if t.get("pagina") else "") + f": {corpo}"

    def aprender_pdf(self, caminho, aviso=None):
        """Le um PDF, divide em trechos e guarda no PC e na nuvem. Devolve quantos trechos."""
        try:
            from pypdf import PdfReader
        except ImportError:
            raise RuntimeError("falta o componente pypdf (rode o INSTALAR.bat de novo)")
        fonte = os.path.basename(caminho)
        leitor = PdfReader(caminho)
        novos = []
        for num, pag in enumerate(leitor.pages, 1):
            try:
                txt = pag.extract_text() or ""
            except Exception:
                txt = ""
            txt = re.sub(r"-\n(\w)", r"\1", txt)
            txt = re.sub(r"\s*\n\s*", " ", txt)
            txt = re.sub(r"\s{2,}", " ", txt).strip()
            if len(txt) < 40:
                continue
            atual = ""
            for f in frases(txt) or [txt]:
                if len(atual) + len(f) > 700 and atual:
                    novos.append({"fonte": fonte, "pagina": num, "trecho": atual.strip()})
                    atual = ""
                atual += " " + f
            if atual.strip():
                novos.append({"fonte": fonte, "pagina": num, "trecho": atual.strip()})
            if aviso and num % 20 == 0:
                aviso(f"Lendo {fonte}: página {num} de {len(leitor.pages)}")
        if not novos:
            raise RuntimeError("não achei texto nesse PDF (pode ser um PDF de imagem/escaneado)")
        for t in novos:
            t["norm"] = norm(t["trecho"])
        with self.lock:
            self.docs["trechos"] = [t for t in self.docs.get("trechos", []) if t.get("fonte") != fonte] + novos
            self.docs.setdefault("fontes", {})[fonte] = {"trechos": len(novos), "quando": time.strftime("%Y-%m-%d")}
            _salvar_json(DOCS_PATH, self.docs)
            self.bm25 = BM25(self.docs["trechos"])
        if self.nuvem.ativa():
            try:
                self.nuvem.rpc("robo_apagar_fonte", p_fonte=fonte)
                for i in range(0, len(novos), 60):
                    lote = [{"pagina": t["pagina"], "trecho": t["trecho"], "norm": t["norm"]} for t in novos[i:i + 60]]
                    self.nuvem.rpc("robo_aprender_trechos", p_fonte=fonte, p_trechos=lote)
            except Exception as e:
                log.info("nuvem pdf: %s", e)
        return len(novos)

    def aprender_pasta(self, pasta, aviso=None, refazer=False):
        feitos, erros = [], []
        ja = self.docs.get("fontes", {})
        for raiz_, _, arqs in os.walk(pasta):
            for a in sorted(arqs):
                if not a.lower().endswith(".pdf") or (a in ja and not refazer):
                    continue
                try:
                    if aviso:
                        aviso(f"Aprendendo {a}...")
                    feitos.append((a, self.aprender_pdf(os.path.join(raiz_, a), aviso)))
                except Exception as e:
                    erros.append((a, str(e)))
                    log.warning("pdf %s: %s", a, e)
        return feitos, erros

    # ---------- internet ----------
    def internet(self, texto):
        """Clima, cotacao e noticias. Se for um desses assuntos e a internet falhar, avisa (nao inventa)."""
        try:
            return self._internet(texto)
        except Exception as e:
            log.info("internet falhou: %s", e)
            return {"reply": f"Não consegui buscar isso na internet agora, {self.nome()}. Confere a conexão e me pergunta de novo.",
                    "action": "scratch", "origem": "internet-erro"}

    def _internet(self, texto):
        n = norm(texto)
        if re.search(r"\b(clima|tempo|chover|chove|chuva|temperatura|calor|frio|previsao|graus|sol)\b", n) \
                and not re.search(r"\b(tempo de|quanto tempo|meu tempo|tempo livre|tempo para|perder tempo)\b", n):
            return self.clima(n)
        if re.search(r"\b(cotacao|quanto (esta|ta|custa|vale|e)|preco|valor|vale)\b", n) or re.search(r"\b(dolar|euro|bitcoin)\b", n):
            for nomes, cod, falado in MOEDAS:
                if any(re.search(r"\b" + x + r"\b", n) for x in nomes):
                    return self.cotacao(cod, falado)
        if re.search(r"\b(noticia|noticias|novidades|aconteceu hoje|manchete|manchetes|jornal)\b", n):
            return self.noticias(n)
        return None

    def _local(self, n):
        m = re.search(r"\b(?:em|no|na|de|para) ([a-z][a-z ]{2,30}?)(?: hoje| amanha| agora| essa semana| esta semana|$)", n)
        cidade = None
        if m:
            c = m.group(1).strip()
            if c not in ("hoje", "amanha", "agora", "semana", "tempo", "clima", "previsao", "fim de semana") and not c.startswith("o tempo"):
                cidade = c
        cidade = cidade or norm(self.cfg.get("cidade", "Fortaleza - CE").split(" - ")[0])
        if cidade in CIDADES_FIXAS:
            return CIDADES_FIXAS[cidade]
        import urllib.parse
        g = baixar_json("https://geocoding-api.open-meteo.com/v1/search?count=1&language=pt&country=BR&name="
                        + urllib.parse.quote(cidade)).get("results") or \
            baixar_json("https://geocoding-api.open-meteo.com/v1/search?count=1&language=pt&name="
                        + urllib.parse.quote(cidade)).get("results")
        if not g:
            return None
        return g[0]["latitude"], g[0]["longitude"], g[0]["name"]

    def clima(self, n):
        loc = self._local(n)
        if not loc:
            return {"reply": f"Não achei essa cidade, {self.nome()}. Fala de novo o nome da cidade?", "action": "scratch", "origem": "internet"}
        lat, lon, cidade = loc
        d = baixar_json(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                        "&current=temperature_2m,apparent_temperature,weather_code,relative_humidity_2m"
                        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
                        "&timezone=auto&forecast_days=3")
        dia = 1 if "amanha" in n else 0
        dd = d["daily"]
        cmax, cmin = round(dd["temperature_2m_max"][dia]), round(dd["temperature_2m_min"][dia])
        chuva = dd.get("precipitation_probability_max", [None] * 3)[dia]
        desc = CLIMA_COD.get(dd["weather_code"][dia], "tempo variável")
        if dia == 0:
            c = d["current"]
            agora = CLIMA_COD.get(c["weather_code"], desc)
            txt = (f"Agora em {cidade} faz {round(c['temperature_2m'])} graus, tempo {agora}. "
                   f"Hoje a máxima é de {cmax} e a mínima de {cmin} graus")
        else:
            txt = f"Amanhã em {cidade}: {desc}, máxima de {cmax} e mínima de {cmin} graus"
        if chuva is not None:
            txt += f", e {chuva}% de chance de chuva" + (". Leva o guarda-chuva!" if chuva >= 60 else ".")
        else:
            txt += "."
        return {"reply": txt, "action": "present", "origem": "internet"}

    def cotacao(self, cod, falado):
        d = baixar_json(f"https://economia.awesomeapi.com.br/json/last/{cod}-BRL")
        x = d[f"{cod}BRL"]
        v = float(x["bid"])
        var = float(x.get("pctChange") or 0)
        valor = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        reais, cent = valor.split(",")
        dir_ = "subiu" if var > 0 else "caiu" if var < 0 else "ficou estável"
        txt = f"O {falado} está em {reais} reais e {cent} centavos"
        if var:
            txt += f". Hoje {dir_} {str(round(abs(var), 2)).replace('.', ',')}%"
        return {"reply": txt + ".", "action": "present", "origem": "internet"}

    def noticias(self, n):
        import xml.etree.ElementTree as ET
        secao, nome_secao = "", ""
        for palavras, s in NOTICIAS:
            if any(re.search(r"\b" + p + r"\b", n) for p in palavras):
                secao, nome_secao = s + "/", palavras[0]
                break
        url = f"https://g1.globo.com/rss/g1/{secao}"
        raiz_xml = ET.fromstring(baixar(url))
        titulos = [i.findtext("title", "").strip() for i in raiz_xml.iter("item")][:3]
        titulos = [t for t in titulos if t]
        if not titulos:
            return None
        intro = f"As principais notícias de {nome_secao} agora" if nome_secao else "As principais notícias agora"
        return {"reply": intro + ": " + ". ".join(titulos) + ".", "action": "present", "origem": "internet"}

    PERGUNTA_WIKI = re.compile(
        r"^(?:(?:me )?(?:fala|fale|conta|conte|explica|explique)(?: um pouco)? (?:sobre|de|do|da)|"
        r"pesquis\w*(?: sobre| por)?|o que (?:e|foi|sao|significa)|quem (?:e|foi|era|sao|inventou|criou|descobriu)|"
        r"(?:voce )?(?:sabe|conhece) (?:o que e|quem e|quem foi|sobre)|qual (?:e|foi) a historia d[eoa]s?)\s+(.+)$")

    def wikipedia(self, texto):
        import urllib.parse
        n = re.sub(r"^(?:bravus|ei|oi|ola)\s+", "", norm(texto))
        m = self.PERGUNTA_WIKI.match(n)
        if not m:
            return None
        assunto = re.sub(r"^(?:o|a|os|as|um|uma)\s+", "", m.group(1)).strip()
        if len(assunto) < 2:
            return None
        busca = baixar_json("https://pt.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=1&srsearch="
                            + urllib.parse.quote(assunto))
        res = busca.get("query", {}).get("search", [])
        if not res:
            return None
        titulo = res[0]["title"]
        s = baixar_json("https://pt.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(titulo.replace(" ", "_")))
        ext = s.get("extract") or ""
        if not ext or s.get("type") == "disambiguation":
            return None
        fr = frases(re.sub(r"\s*\([^)]*\)", "", ext))   # tira os parenteses (datas de nascimento etc.)
        resp = " ".join(fr[:2])
        if len(resp) > 450:
            resp = resp[:450].rsplit(" ", 1)[0] + "..."
        self.ultimo = {"wiki": titulo, "frases": fr}
        return {"reply": resp, "action": "present", "origem": "wikipedia", "fonte": titulo}

    def fala_mais(self):
        u = self.ultimo
        if isinstance(u, dict) and u.get("wiki"):
            resto = u["frases"][2:5]
            if resto:
                u["frases"] = u["frases"][:2] + u["frases"][5:]
                return " ".join(resto)
        return None


def montar_codigo_nuvem(url, chave, token):
    """Gera o codigo que o Andrade cola no menu do robo (Conectar memoria na nuvem)."""
    d = json.dumps({"u": url, "k": chave, "t": token}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(d).decode("ascii").rstrip("=")
