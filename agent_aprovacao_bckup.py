import os
import time
from typing import Tuple, Optional

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeoutError

BASE_URL = os.getenv("BASE_URL", "")
USER = os.getenv("APP_USER", "")
PASS = os.getenv("APP_PASS", "")

PROFILE_DIR = os.getenv("PW_PROFILE_DIR", ".pw-profile")

# Bloqueia qualquer tag que comece com isso, ex:
# "62.247.707 FABIOLA BERTO GOMES (1)" ou "(2)" etc.
BLOCK_PREFIX = "62.247.707 FABIOLA BERTO GOMES ("

DEFAULT_SEARCH_TERM = "LANTERNA"


def norm(s: str) -> str:
    return " ".join((s or "").split())


def safe_text(locator, default="") -> str:
    try:
        return norm(locator.inner_text())
    except Exception:
        return default


def paint_button_red(button_locator):
    try:
        button_locator.evaluate(
            """(btn) => {
                btn.setAttribute("data-processed", "true");
                btn.style.backgroundColor = "#b91c1c";
                btn.style.borderColor = "#b91c1c";
                btn.style.color = "#ffffff";
            }"""
        )
    except Exception:
        pass


def maybe_click_agora_nao(page):
    try:
        btn = page.locator('button:has-text("Agora não")').first
        btn.wait_for(state="visible", timeout=2500)
        btn.click()
        page.wait_for_timeout(300)
        print("Popup detectado: cliquei em 'Agora não'.")
    except PWTimeoutError:
        pass


def wait_until_enabled(locator, timeout_ms=15000, poll_ms=200) -> bool:
    """
    Playwright Locator.wait_for() não suporta state='enabled'.
    Então checamos is_enabled() em loop.
    """
    deadline = time.time() + (timeout_ms / 1000.0)
    while time.time() < deadline:
        try:
            if locator.is_enabled():
                return True
        except Exception:
            pass
        time.sleep(poll_ms / 1000.0)
    return False


def wait_sku_table_loaded(page, dialog_locator, timeout_ms=25000, stable_ms=600, poll_ms=200):
    dialog_locator.wait_for(state="visible", timeout=timeout_ms)

    print("Aguardando carregamento da lista de SKUs (tbody)...")
    tbody = dialog_locator.locator("tbody.p-datatable-tbody")
    tbody.wait_for(state="attached", timeout=timeout_ms)

    rows = dialog_locator.locator("tbody.p-datatable-tbody tr")

    # tenta garantir que pelo menos uma linha apareça visível
    try:
        rows.first.wait_for(state="visible", timeout=timeout_ms)
    except PWTimeoutError:
        pass

    elapsed = 0
    last_count = -1
    stable_for = 0

    while elapsed < timeout_ms:
        c = rows.count()
        if c == last_count and c > 0:
            stable_for += poll_ms
            if stable_for >= stable_ms:
                break
        else:
            stable_for = 0
            last_count = c

        page.wait_for_timeout(poll_ms)
        elapsed += poll_ms

    row_count = rows.count()
    print(f"Lista de SKUs carregada (estável). Linhas: {row_count}")
    return rows, row_count


def ensure_logged_in(page):
    page.goto(BASE_URL, wait_until="domcontentloaded")
    page.wait_for_timeout(300)

    maybe_click_agora_nao(page)

    pwd = page.locator('input[type="password"]')
    if pwd.count() == 0:
        print("Sessão já está logada — pulando login.")
        return

    if not USER or not PASS:
        raise SystemExit("Sessão não está logada. Defina APP_USER e APP_PASS para o fallback de login.")

    print("Tela de login detectada — fazendo login com APP_USER/APP_PASS...")
    page.fill('input[name]', USER)
    page.fill('input[type="password"]', PASS)
    page.click('button:has-text("entrar")')
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(800)


def prompt_user_inputs() -> Tuple[str, int]:
    """
    Pergunta no terminal (antes de logar):
    - termo de busca (default LANTERNA)
    - página inicial (default 1)
    """
    try:
        term = input(f"Termo de busca (default: {DEFAULT_SEARCH_TERM}): ").strip()
    except EOFError:
        term = ""

    if not term:
        term = DEFAULT_SEARCH_TERM

    try:
        start_page_raw = input("Começar na página (inteiro, default: 1): ").strip()
    except EOFError:
        start_page_raw = ""

    if not start_page_raw:
        start_page = 1
    else:
        try:
            start_page = int(start_page_raw)
            if start_page < 1:
                start_page = 1
        except ValueError:
            print("Valor inválido. Usando página 1.")
            start_page = 1

    return term, start_page


def go_to_page_number(page, target_page: int, max_clicks: int = 600) -> bool:
    """
    Navega na paginação até a página desejada, clicando em "Próxima Página".
    Após cada clique, espera o aria-current="page" mudar de fato (evita "passar direto").
    """
    if target_page <= 1:
        return True

    paginator = page.locator("div.p-paginator").first
    paginator.wait_for(state="visible", timeout=15000)

    def get_current_page() -> Optional[int]:
        cur = paginator.locator('button[aria-current="page"]').first
        if cur.count() == 0:
            return None
        try:
            return int(norm(cur.inner_text()))
        except Exception:
            return None

    js_wait_page_change = """
        (prev) => {
            const el = document.querySelector('div.p-paginator button[aria-current="page"]');
            if (!el) return false;
            const n = parseInt((el.textContent || '').trim(), 10);
            return Number.isFinite(n) && n !== prev;
        }
    """

    cur = get_current_page()
    if cur is None:
        print("⚠️ Não consegui detectar a página atual. Vou assumir 1.")
        cur = 1

    clicks = 0
    while cur < target_page and clicks < max_clicks:
        next_btn = paginator.locator('button.p-paginator-next[aria-label="Próxima Página"]').first
        next_btn.wait_for(state="visible", timeout=15000)

        if not next_btn.is_enabled():
            print("⚠️ Botão 'Próxima Página' está desabilitado. Não dá para avançar.")
            return False

        prev = cur
        next_btn.click()

        # 1) espera a paginação realmente mudar
        try:
            page.wait_for_function(js_wait_page_change, arg=prev, timeout=15000)
        except PWTimeoutError:
            page.wait_for_timeout(600)

        # 2) lê a página atual (com fallback)
        cur2 = get_current_page()
        if cur2 is None:
            page.wait_for_timeout(600)
            cur2 = get_current_page()

        if cur2 is None:
            clicks += 1
            print(f"⚠️ Cliquei mas não consegui ler a página atual (tentativa {clicks}).")
            continue

        cur = cur2
        clicks += 1
        print(f"➡️ Agora na página {cur} (alvo: {target_page})")

        # 3) dá tempo do Angular/PrimeNG re-renderizar a listagem antes do próximo clique
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        page.wait_for_timeout(250)

    return (cur == target_page)


def copy_text_to_clipboard(page, text: str):
    """
    Copia para clipboard:
    1) tenta navigator.clipboard.writeText
    2) fallback: textarea + execCommand('copy')
    """
    ok = False
    try:
        ok = page.evaluate(
            """async (t) => {
                try { await navigator.clipboard.writeText(t); return true; }
                catch (e) { return false; }
            }""",
            text,
        )
    except Exception:
        ok = False

    if ok:
        return

    # fallback robusto
    try:
        page.evaluate(
            """(t) => {
                const ta = document.createElement('textarea');
                ta.value = t;
                ta.style.position = 'fixed';
                ta.style.left = '-9999px';
                ta.style.top = '0';
                document.body.appendChild(ta);
                ta.focus();
                ta.select();
                document.execCommand('copy');
                ta.remove();
            }""",
            text,
        )
    except Exception:
        pass


def inject_continue_ui(page):
    """
    Injeta UI única:
    - botão flutuante (bottom-right, como antes)
    - atalho Ctrl+Enter / Cmd+Enter
    Seta window.__PW_RESUME__ = true
    """
    js = r"""
    (() => {
      // sempre recria o botão (porque o DOM muda entre popups)
      const old = document.getElementById('pw-continue-automation');
      if (old) old.remove();

      window.__PW_RESUME__ = false;

      const btn = document.createElement('button');
      btn.id = 'pw-continue-automation';
      btn.textContent = '▶ Continuar automação';
      btn.style.position = 'fixed';
      btn.style.right = '24px';
      btn.style.bottom = '24px';
      btn.style.zIndex = '999999';
      btn.style.padding = '12px 16px';
      btn.style.borderRadius = '999px';
      btn.style.border = '1px solid #111';
      btn.style.boxShadow = '0 6px 20px rgba(0,0,0,.25)';
      btn.style.background = '#111827';
      btn.style.color = '#fff';
      btn.style.fontWeight = '700';
      btn.style.cursor = 'pointer';
      btn.style.fontFamily = 'system-ui, -apple-system, Segoe UI, Roboto, sans-serif';

      btn.onclick = () => { window.__PW_RESUME__ = true; };

      document.body.appendChild(btn);

      // adiciona listener de atalho (somente uma vez por página)
      if (!window.__PW_KEYBOUND__) {
        window.__PW_KEYBOUND__ = true;
        window.addEventListener('keydown', (e) => {
          const isMac = navigator.platform.toUpperCase().includes('MAC');
          const mod = isMac ? e.metaKey : e.ctrlKey;
          if (mod && e.key === 'Enter') {
            window.__PW_RESUME__ = true;
          }
        }, true);
      }
    })();
    """
    try:
        page.evaluate(js)
    except Exception:
        pass


def wait_user_resume(page, timeout_minutes=30, poll_ms=250) -> bool:
    """
    Espera o usuário clicar no botão ou usar Ctrl+Enter/Cmd+Enter.
    """
    inject_continue_ui(page)
    print(f"⏸️ Aguardando você editar e continuar (botão ▶ ou Ctrl+Enter/Cmd+Enter). Timeout: {timeout_minutes} min.")

    deadline = time.time() + timeout_minutes * 60
    while time.time() < deadline:
        try:
            resumed = page.evaluate("() => window.__PW_RESUME__ === true")
            if resumed:
                return True
        except Exception:
            pass
        page.wait_for_timeout(poll_ms)

    print("⚠️ Timeout esperando você continuar.")
    return False


def process_publicacao_series(page, sku_dialog, timeout_ms_popup=45000, timeout_user_minutes=30) -> bool:
    """
    Processa 1..N popups "Publicação".
    Para cada popup:
      - espera abrir
      - copia title+description pro clipboard
      - espera usuário liberar
      - clica em Publicar
      - espera popup fechar
    Ao final:
      - fecha o popup da lista de SKUs
    """
    idx = 1

    while True:
        pub = page.locator('div[role="dialog"][aria-modal="true"]:has-text("Publicação")').first
        try:
            pub.wait_for(state="visible", timeout=4000)
        except PWTimeoutError:
            break  # não apareceu (acabou a sequência)

        # garante campos carregados (sem sleep fixo)
        try:
            pub.locator('input[name="title"]').first.wait_for(state="visible", timeout=timeout_ms_popup)
            pub.locator('textarea[name="description"]').first.wait_for(state="visible", timeout=timeout_ms_popup)
            pub.locator('button:has-text("Publicar")').first.wait_for(state="visible", timeout=timeout_ms_popup)
        except PWTimeoutError:
            print("⚠️ Popup de Publicação apareceu mas não carregou os campos a tempo.")
            return False

        # captura valores
        try:
            title_val = norm(pub.locator('input[name="title"]').first.input_value())
        except Exception:
            title_val = ""

        try:
            desc_val = norm(pub.locator('textarea[name="description"]').first.input_value())
        except Exception:
            desc_val = ""

        payload = f"título: {title_val}\ndescrição: {desc_val}\n"
        copy_text_to_clipboard(page, payload)
        print(f"\n📋 Publicação #{idx}: copiei title+description para o clipboard.")

        # espera usuário
        ok = wait_user_resume(page, timeout_minutes=timeout_user_minutes)
        if not ok:
            return False

        # publicar
        pub_btn = pub.locator('button[type="submit"]:has-text("Publicar")').first
        pub_btn.wait_for(state="visible", timeout=15000)
        if not wait_until_enabled(pub_btn, timeout_ms=15000):
            print("⚠️ 'Publicar' parece desabilitado. Tentando clicar mesmo assim (fallback).")

        try:
            pub_btn.click()
        except Exception as e:
            print(f"⚠️ Falha ao clicar 'Publicar': {e}")
            return False

        # aguarda popup sumir (hidden ou detached)
        try:
            pub.wait_for(state="hidden", timeout=timeout_ms_popup)
        except Exception:
            try:
                pub.wait_for(state="detached", timeout=timeout_ms_popup)
            except Exception:
                pass

        print(f"✅ Publicação #{idx} finalizada.")
        idx += 1

        # micro respiro para o próximo popup (se houver) renderizar
        page.wait_for_timeout(300)

    # acabou a sequência: fecha lista de SKUs
    try:
        close_btn = sku_dialog.locator('button[aria-label="Fechar"]').first
        close_btn.wait_for(state="visible", timeout=15000)
        close_btn.click()
        try:
            sku_dialog.wait_for(state="hidden", timeout=15000)
        except Exception:
            try:
                sku_dialog.wait_for(state="detached", timeout=15000)
            except Exception:
                pass
        print("🧾 Fechei o popup da lista de SKUs.")
    except Exception as e:
        print(f"⚠️ Não consegui fechar a lista de SKUs automaticamente: {e}")

    return True


def run():
    if not BASE_URL:
        raise SystemExit("Defina a variável de ambiente BASE_URL")

    search_term, start_page = prompt_user_inputs()
    print(f"\n🔎 Termo escolhido: {search_term}")
    print(f"📄 Página inicial: {start_page}\n")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            headless=False,
        )

        page = context.new_page()

        print("Abrindo sistema...")
        ensure_logged_in(page)

        print("Clicando em Catálogo (abre nova aba)...")
        page.wait_for_selector("text=Catálogo", timeout=15000)
        with context.expect_page(timeout=15000) as new_page_info:
            page.click("text=Catálogo")
        new_page = new_page_info.value

        new_page.bring_to_front()
        new_page.wait_for_load_state("domcontentloaded")
        new_page.wait_for_load_state("networkidle")
        new_page.wait_for_timeout(800)

        print("Clicando na imagem RUFATO...")
        rufato_img = new_page.locator('img[alt="RUFATO"]').first
        rufato_img.wait_for(state="visible", timeout=15000)
        rufato_img.scroll_into_view_if_needed()
        rufato_img.click()
        new_page.wait_for_load_state("networkidle")
        new_page.wait_for_timeout(900)

        print(f"Preenchendo Pesquisa... com {search_term}")
        new_page.locator('input[type="search"][placeholder="Pesquisa..."]').first.fill(search_term)

        print("Limpando Filtros Especiais (se houver)...")
        clear_icon = new_page.locator(".p-select-clear-icon").first
        try:
            clear_icon.wait_for(state="visible", timeout=2000)
            clear_icon.click()
        except PWTimeoutError:
            pass

        print("Clicando no botão de busca...")
        new_page.locator('button:has(i.pi.pi-search)').first.click()
        new_page.wait_for_load_state("networkidle")
        new_page.wait_for_timeout(1100)

        # Vai para a página inicial desejada antes de varrer
        if start_page > 1:
            print(f"\nIndo para a página {start_page} antes de varrer...")
            ok = go_to_page_number(new_page, start_page)
            if not ok:
                print("⚠️ Não consegui chegar na página solicitada. Vou continuar da página atual.")

        # Loop por páginas
        while True:
            print("\nVarrendo cards DISPONÍVEIS...")
            new_page.wait_for_selector('div.grid.grid-cols-12.gap-3.p-4', timeout=15000)

            cards = new_page.locator("div.col-span-2.ng-star-inserted")
            total = cards.count()
            print(f"Total de cards encontrados nesta página: {total}")

            for i in range(total):
                card = cards.nth(i)

                is_available = card.locator("p-tag.p-tag-success").count() > 0
                is_unavailable = card.locator("p-tag.p-tag-danger").count() > 0

                sku = safe_text(card.locator("span.text-lg").first)
                title = safe_text(card.locator("div.text-center.font-bold.text-lg span").first)

                if is_unavailable:
                    print(f"[{i}] PULANDO (Indisponível) SKU={sku} | {title}")
                    continue
                if not is_available:
                    tag_txt = safe_text(card.locator("p-tag").first)
                    print(f"[{i}] PULANDO (status desconhecido='{tag_txt}') SKU={sku} | {title}")
                    continue

                announce_btn = card.locator('button:has-text("Anunciar")').first
                paint_button_red(announce_btn)

                print(f"\n[{i}] DISPONÍVEL -> clicando 'Anunciar' | SKU={sku} | {title}")
                announce_btn.scroll_into_view_if_needed()
                announce_btn.wait_for(state="visible", timeout=10000)
                announce_btn.click()

                sku_dialog = new_page.locator('div[role="dialog"][aria-modal="true"]').first
                rows, row_count = wait_sku_table_loaded(new_page, sku_dialog, timeout_ms=25000)

                selected = 0
                for r in range(row_count):
                    row = rows.nth(r)

                    info_tags = row.locator("p-tag.p-tag-info")
                    blocked = False
                    for t in range(info_tags.count()):
                        txt = safe_text(info_tags.nth(t))
                        if BLOCK_PREFIX in txt:
                            blocked = True
                            break

                    if blocked:
                        print(f" - Linha {r}: BLOQUEADA (FABIOLA (N))")
                        continue

                    checkbox = row.locator("td").first.locator('input.p-checkbox-input').first
                    checkbox.click()
                    selected += 1
                    print(f" - Linha {r}: CHECK marcado")
                    new_page.wait_for_timeout(250)

                if selected == 0:
                    print("Nenhuma linha elegível. Fechando popup e indo para o próximo card...")
                    close_btn = sku_dialog.locator('button[aria-label="Fechar"]').first
                    close_btn.click()
                    try:
                        sku_dialog.wait_for(state="hidden", timeout=15000)
                    except PWTimeoutError:
                        pass
                    new_page.wait_for_timeout(250)
                    continue

                print(f"Selecionados {selected}. Clicando no botão 'Anunciar ({selected})'...")
                anunciar_x_btn = sku_dialog.locator('thead button:has-text("Anunciar")').first
                anunciar_x_btn.wait_for(state="visible", timeout=15000)

                if not wait_until_enabled(anunciar_x_btn, timeout_ms=15000):
                    print("⚠️ Botão 'Anunciar (X)' ainda parece desabilitado. Tentando clicar mesmo assim (fallback).")

                try:
                    anunciar_x_btn.click()
                except Exception as e:
                    print(f"⚠️ Falha ao clicar 'Anunciar (X)': {e}. Indo para o modo depuração.")
                    new_page.wait_for_timeout(30 * 60 * 1000)
                    return

                # Popup Selecionar Contas
                accounts_dialog = new_page.locator('div[role="dialog"]:has-text("Selecionar Contas")').first
                accounts_dialog.wait_for(state="visible", timeout=15000)

                print("No popup 'Selecionar Contas': clicando 'Selecionar Todas'...")
                selecionar_todas_btn = accounts_dialog.locator('button:has-text("Selecionar Todas")').first
                selecionar_todas_btn.wait_for(state="visible", timeout=15000)
                selecionar_todas_btn.click()

                print("Clicando 'Continuar'...")
                continuar_btn = accounts_dialog.locator('button:has-text("Continuar")').first
                continuar_btn.wait_for(state="visible", timeout=15000)

                if not wait_until_enabled(continuar_btn, timeout_ms=15000):
                    print("⚠️ 'Continuar' ainda desabilitado. Tentando clicar mesmo assim (fallback).")

                try:
                    continuar_btn.click()
                except Exception as e:
                    print(f"⚠️ Falha ao clicar 'Continuar': {e}. Indo para o modo depuração.")
                    new_page.wait_for_timeout(30 * 60 * 1000)
                    return

                # opcional: espera o dialog de contas sumir (evita "corrida")
                try:
                    accounts_dialog.wait_for(state="hidden", timeout=15000)
                except Exception:
                    pass

                # ✅ aqui entra o fluxo robusto: 1..N popups "Publicação"
                print("Processando popups de 'Publicação' (1..N) para os SKUs selecionados...")
                ok = process_publicacao_series(new_page, sku_dialog, timeout_ms_popup=45000, timeout_user_minutes=30)
                if not ok:
                    print("\n🟡 Indo para modo depuração (browser aberto por 30 minutos).")
                    new_page.wait_for_timeout(30 * 60 * 1000)
                    return

                print("🔁 Finalizei publicação(ões) e fechei a lista de SKUs. Indo para o próximo azuleijo...")
                new_page.wait_for_timeout(300)

            # terminou a página atual -> tenta ir para próxima
            paginator = new_page.locator("div.p-paginator").first
            if paginator.count() == 0:
                print("⚠️ Não achei paginação. Encerrando.")
                break

            next_btn = paginator.locator('button.p-paginator-next[aria-label="Próxima Página"]').first
            if next_btn.count() == 0 or not next_btn.is_enabled():
                print("\n🏁 Cheguei ao fim (não há próxima página habilitada).")
                break

            print("\n➡️ Página varrida. Indo para a próxima página...")
            next_btn.click()

            # espera a página realmente mudar (evita clicar rápido demais e “pular”)
            try:
                new_page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            new_page.wait_for_timeout(700)

        print("\n🟡 Browser ficará aberto por 30 minutos para depuração.")
        new_page.wait_for_timeout(30 * 60 * 1000)


if __name__ == "__main__":
    run()