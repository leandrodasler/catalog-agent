code --versionfrom extensions.chatgpt_client import ChatGPTClient
from extensions.publication_logic import extract_title_desc
from extensions.hooks import Hooks, PublicationContext


class MyHooks(Hooks):
    def __init__(self):
        self.chatgpt = ChatGPTClient()

    def _emit_beep(self, page):
        # 🔔 ALERTA SONORO (terminal)
        try:
            print("\a", end="", flush=True)
        except Exception:
            pass

        # 🔔 ALERTA SONORO (browser) — útil quando o terminal está no background
        try:
            page.evaluate(
                """
                () => {
                    try {
                        const AudioContext = window.AudioContext || window.webkitAudioContext;
                        if (!AudioContext) return;

                        const ctx = new AudioContext();
                        const osc = ctx.createOscillator();
                        const gain = ctx.createGain();

                        osc.type = 'sine';
                        osc.frequency.value = 880; // Hz

                        gain.gain.value = 0.05; // volume baixo

                        osc.connect(gain);
                        gain.connect(ctx.destination);

                        osc.start();

                        setTimeout(() => {
                            try { osc.stop(); } catch (e) {}
                            try { ctx.close(); } catch (e) {}
                        }, 140);
                    } catch (e) {}
                }
                """
            )
        except Exception:
            pass

    # =========================
    # Etapas gerais do fluxo
    # =========================
    def before_login(self):
        return

    def after_login(self):
        return

    def before_open_catalog(self):
        return

    def after_open_catalog(self):
        return

    # =========================
    # Publicação (popup "Publicação")
    # =========================
    def on_publicacao_open(self, page, dialog, ctx: PublicationContext):
        # Beep SEM depender do title/description estar hidratado.
        self._emit_beep(page)
        return

    def on_publicacao_opened(self, page, dialog, ctx: PublicationContext):
        # pega title/description atuais do popup
        title, desc = extract_title_desc(dialog)

        # chama API e recebe nova descrição
        new_desc = self.chatgpt.rewrite_description(title, desc)

        # aplica no campo description (no popup atual)
        dialog.locator('textarea[name="description"]').first.fill(new_desc)

        print("✅ Descrição atualizada automaticamente via ChatGPT.")

    def on_publicacao_before_wait_user(self, page, dialog, ctx: PublicationContext):
        return

    def on_publicacao_after_publish(self, page, ctx: PublicationContext):
        return
