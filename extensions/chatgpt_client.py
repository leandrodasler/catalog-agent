import os
import json
import ssl
import time
import urllib.request
import urllib.error


PROMPT_REWRITE_DESCRIPTION = """
Reescreva APENAS a DESCRIÇÃO do produto. Nunca altere o título. Retorne somente a descrição final, sem comentários ou colocar novamente o título.
Corrija ortografia, padronize o texto e melhore SEO, sem inventar informações, compatibilidades ou especificações.
Use linguagem profissional para Mercado Livre Brasil. Liste anos e modelos sempre um por linha.

Estrutura obrigatória:
Início do texto (exatamente assim):
NÓS DA LFL COMERCIO OFERECEMOS TODAS AS PEÇAS PARA SEU #MODELO DO VEÍCULO#. CONFIANÇA E SEGURANÇA.

Depois, nesta ordem:
CARACTERÍSTICAS:
ESPECIFICAÇÕES TÉCNICAS:
(se existir) KIT COMPOSTO DE: ou OPÇÕES DISPONÍVEIS:
COMPATÍVEL COM OS MODELOS:
IMPORTANTE:
Não nos responsabilizamos por instalação mal realizada.
A instalação deve ser feita por um profissional especializado.

Final do texto (exatamente assim):
ENTRE EM CONTATO SE DESEJA ALGUMA OUTRA PEÇA PARA SEU #MODELO DO VEÍCULO#.
LFL COMERCIO: CONFIANÇA E SEGURANÇA.

Regras finais:
Não use emojis.
Não crie dados.
Não use “até” quando os anos estiverem listados individualmente.
""".strip()


class ChatGPTClient:
    def __init__(self):
        self.api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()
        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()

        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY não definido")

    def _extract_output_text(self, data: dict) -> str:
        if isinstance(data.get("output_text"), str):
            return data["output_text"].strip()

        if isinstance(data.get("output"), list):
            parts = []
            for item in data["output"]:
                for c in item.get("content", []):
                    if c.get("type") in ("output_text", "text"):
                        parts.append(c.get("text", "").strip())
            return "\n".join(p for p in parts if p)

        return ""

    def rewrite_description(self, title: str, description: str) -> str:
        instructions = PROMPT_REWRITE_DESCRIPTION

        user_input = (
            f"TÍTULO:\n{(title or '').strip()}\n\n"
            f"DESCRIÇÃO ATUAL:\n{(description or '').strip()}\n"
        )

        payload = {
            "model": self.model,
            "instructions": instructions,
            "input": user_input,
        }

        print("\n================ OPENAI REQUEST ================")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print("================================================\n")

        url = f"{self.base_url}/responses"
        req = urllib.request.Request(
            url=url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )

        def _do_request(ctx):
            with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
                return resp.read().decode("utf-8", errors="replace")

        raw = None
        last_error = None

        for attempt in range(3):
            try:
                raw = _do_request(ssl.create_default_context())
                break

            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
                print("\n================ OPENAI RESPONSE (HTTP ERROR) ================")
                print(body)
                print("=============================================================\n")

                if e.code == 429:
                    wait = 2 ** (attempt + 1)
                    print(f"⚠️ HTTP 429 — retry em {wait}s")
                    time.sleep(wait)
                    last_error = e
                    continue
                raise

            except Exception as e:
                msg = str(e)
                if "CERTIFICATE_VERIFY_FAILED" in msg:
                    print("⚠️ SSL CERT VERIFY FAILED — fallback inseguro")
                    try:
                        raw = _do_request(ssl._create_unverified_context())
                        break
                    except Exception as e2:
                        last_error = e2
                        continue
                raise

        if raw is None:
            raise RuntimeError(f"Falha após retries: {last_error}")

        print("\n================ OPENAI RESPONSE ================")
        print(raw)
        print("================================================\n")

        data = json.loads(raw)
        out_text = self._extract_output_text(data)

        if not out_text:
            raise RuntimeError("Resposta vazia da OpenAI")

        print("\n================ DESCRIPTION FINAL ================")
        print(out_text)
        print("==================================================\n")

        return out_text