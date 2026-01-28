import re

try:
    import pyperclip
except Exception:
    pyperclip = None


def extract_title_desc(dialog):
    title = ""
    desc = ""
    try:
        title_el = dialog.locator('input[name="title"]').first
        title = (title_el.input_value() or "").strip()
    except Exception:
        pass

    try:
        desc_el = dialog.locator('textarea[name="description"]').first
        desc = (desc_el.input_value() or "").strip()
    except Exception:
        pass

    return title, desc


def default_clipboard_payload(title: str, desc: str) -> str:
    title = (title or "").strip()
    desc = (desc or "").strip()
    return f"{title}\n\n{desc}".strip()


def copy_text_to_clipboard(page, text: str):
    text = text or ""
    ok = False

    # 1) tenta via pyperclip (local)
    try:
        if pyperclip is not None:
            pyperclip.copy(text)
            ok = True
    except Exception:
        pass

    # 2) fallback: tenta pelo browser (nem sempre funciona por permissão)
    if not ok:
        try:
            page.evaluate(
                """async (t) => {
                    try {
                        await navigator.clipboard.writeText(t);
                        return true;
                    } catch (e) {
                        return false;
                    }
                }""",
                text,
            )
            ok = True
        except Exception:
            pass

    return ok


# ============================================================
# ✅ NOVO: setar description no textarea + disparar eventos
# ============================================================
def set_description_value(page, dialog, new_description: str):
    """
    Escreve no textarea[name="description"] e dispara eventos para o Angular/PrimeNG perceber.
    """
    new_description = (new_description or "").strip()

    ta = dialog.locator('textarea[name="description"]').first
    ta.wait_for(state="visible", timeout=20000)

    # garante foco + limpa + preenche
    try:
        ta.click()
    except Exception:
        pass

    try:
        ta.fill(new_description)
    except Exception:
        # fallback: via evaluate
        page.evaluate(
            """({el, val}) => {
                el.value = val;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }""",
            {"el": ta.element_handle(), "val": new_description},
        )
        return

    # reforço de eventos (às vezes o fill não “conecta” no framework)
    try:
        page.evaluate(
            """(el) => {
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }""",
            ta.element_handle(),
        )
    except Exception:
        pass