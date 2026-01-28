import os
import time
from typing import Tuple, Optional

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeoutError

from extensions.my_hooks import MyHooks
from extensions.hooks import PublicationContext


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

    # ✅ Proteção 1: às vezes o tbody nunca aparece (popup bugado)
    try:
        tbody.wait_for(state="attached", timeout=timeout_ms)
    except PWTimeoutError:
        print("⚠️ Timeout esperando tbody da lista de SKUs. Considerando lista vazia.")
        rows = dialog_locator.locator("tbody.p-datatable-tbody tr")
        row_count = 0
        print(f"Lista de SKUs carregada (estável). Linhas: {row_count}")
        return rows, row_count

    rows = dialog_locator.locator("tbody.p-datatable-tbody tr")

    # opcional: tenta esperar a primeira linha ficar visível, mas não bloqueia se não houver
    try:
        rows.first.wait_for(state="visible", timeout=3000)
    except PWTimeoutError:
        pass

    elapsed = 0
    last_count = -1
    stable_for = 0

    # ✅ Proteção 2: considera estável também quando c == 0
    while elapsed < timeout_ms:
        c = rows.count()

        if c == last_count:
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

        try:
            page.wait_for_function(js_wait_page_change, arg=prev, timeout=15000)
        except PWTimeoutError:
            page.wait_for_timeout(600)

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

        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        page.wait_for_timeout(300)

    return (cur == target_page)


def inject_continue_ui(page):
    js = r"""
    (() => {
      // sempre reinjeta (os dialogs re-renderizam bastante)
      window.__pw_injected = true;
      window.__pw_resume = false;

      const old = document.getElementById('__pw_continue_btn');
      if (old) old.remove();

      const btn = document.createElement('button');
      btn.id = '__pw_continue_btn';
      btn.textContent = '▶ Continuar automação';
      btn.style.position = 'fixed';
      btn.style.right = '24px';
      btn.style.bottom = '24px';
      btn.style.zIndex = '999999';
      btn.style.padding = '12px 16px';
      btn.style.borderRadius = '999px';
      btn.style.border = '1px solid #111827';
      btn.style.background = '#111827';
      btn.style.color = 'white';
      btn.style.cursor = 'pointer';
      btn.style.fontFamily = 'system-ui, -apple-system, Segoe UI, Roboto, sans-serif';
      btn.style.fontSize = '13px';
      btn.style.boxShadow = '0 8px 20px rgba(0,0,0,.25)';
      btn.style.fontWeight = '700';

      btn.addEventListener('click', () => {
        window.__pw_resume = true;
      });

      document.body.appendChild(btn);

      if (!window.__pw_key_listener_added) {
        window.__pw_key_listener_added = true;
        window.addEventListener('keydown', (e) => {
          const isMac = navigator.platform.toUpperCase().includes('MAC');
          const mod = isMac ? e.metaKey : e.ctrlKey;
          if (mod && e.key === 'Enter') {
            window.__pw_resume = true;
          }
        }, true);
      }
    })();
    """
    try:
        page.evaluate(js)
    except Exception:
        pass


def wait_user_continue(page, timeout_minutes=30, poll_ms=250) -> bool:
    print(f"⏸️ Aguardando você editar e continuar (botão ▶ ou Ctrl+Enter/Cmd+Enter). Timeout: {timeout_minutes} min.")
    inject_continue_ui(page)

    deadline = time.time() + timeout_minutes * 60
    while time.time() < deadline:
        try:
            resumed = page.evaluate("() => !!window.__pw_resume")
            if resumed:
                return True
        except Exception:
            pass
        page.wait_for_timeout(poll_ms)

    print("⚠️ Timeout esperando você continuar.")
    return False

def handle_publicacao_loop(page, sku_dialog, hooks: MyHooks, ctx: PublicationContext, timeout_minutos_usuario=30):
    """
    Processa 1..N popups "Publicação".
    Para cada popup:
      - toca beep (diagnóstico)
      - chama hook que atualiza description via ChatGPT
      - clica em Publicar (auto-continue / qwerty)
    Ao final:
      - fecha o popup da lista de SKUs
    """

    import time

    # =========================
    # Helpers de UI/overlays
    # =========================
    def _try_click(locator, timeout=1500):
        try:
            if locator.count() > 0:
                locator.first.click(timeout=timeout)
                return True
        except Exception:
            pass
        return False

    def _dismiss_toast():
        # No sistema, basta clicar no container para limpar o toast
        try:
            tc = page.locator("#toast-container").first
            if tc.count() > 0 and tc.is_visible():
                tc.click(timeout=1200)
                page.wait_for_timeout(120)
                return True
        except Exception:
            pass
        return False

    def _dismiss_any_dialog_mask():
        """
        Às vezes fica um overlay/mask do p-dynamicdialog interceptando clicks
        (p-dialog-mask / p-overlay-mask). Tentamos clicar nele para fechar.
        """
        selectors = [
            "div.p-dialog-mask.p-overlay-mask",
            "div.p-overlay-mask",
            "div.p-dialog-mask",
        ]
        for sel in selectors:
            try:
                m = page.locator(sel).first
                if m.count() > 0 and m.is_visible():
                    m.click(timeout=1200)
                    page.wait_for_timeout(120)
                    return True
            except Exception:
                continue
        return False

    # =========================
    # Helpers para localizar popup "Publicação"
    # =========================
    def _pub_dialog_visible_first():
        sel = (
            'div[role="dialog"][aria-modal="true"]'
            ':has(input[name="title"])'
            ':has(textarea[name="description"])'
            ':has(button:has-text("Publicar"))'
            ':visible'
        )
        ds = page.locator(sel)
        if ds.count() == 0:
            return None
        return ds.first

    def _get_title_desc(dlg):
        try:
            t = dlg.locator('input[name="title"]').first.input_value()
        except Exception:
            t = ""
        try:
            d = dlg.locator('textarea[name="description"]').first.input_value()
        except Exception:
            d = ""
        return (t or "").strip(), (d or "").strip()

    def _wait_pub_ready(dlg, timeout_ms=25000):
        dlg.wait_for(state="visible", timeout=timeout_ms)
        dlg.locator('input[name="title"]').first.wait_for(state="visible", timeout=timeout_ms)
        dlg.locator('textarea[name="description"]').first.wait_for(state="visible", timeout=timeout_ms)
        dlg.locator('button:has-text("Publicar")').first.wait_for(state="visible", timeout=timeout_ms)

        # garante hidratação do conteúdo antes do hook
        end = time.time() + (timeout_ms / 1000.0)
        while time.time() < end:
            t, d = _get_title_desc(dlg)
            if t or d:
                return
            page.wait_for_timeout(120)

    def _wait_next_or_updated_pub(prev_title: str, prev_desc: str, timeout_ms=45000):
        """
        Aguarda:
          - um NOVO popup "Publicação" (ou o mesmo popup atualizar conteúdo) após publicar
          - OU voltar para lista de SKUs (quando não há mais publicações)
        Retorna: ("PUB", dlg) ou ("SKU_LIST", None) ou ("TIMEOUT", None)
        """
        js = r"""
        ({ prevTitle, prevDesc }) => {
          const isVisible = (el) => !!(el && el.offsetParent !== null);

          const skuListVisible = !!document.querySelector('div[role="dialog"][aria-modal="true"] tbody.p-datatable-tbody');

          const dialogs = Array.from(document.querySelectorAll('div[role="dialog"][aria-modal="true"]'))
            .filter(isVisible)
            .filter(el => el.querySelector('input[name="title"]') && el.querySelector('textarea[name="description"]') &&
              Array.from(el.querySelectorAll('button')).some(b => (b.textContent || '').includes('Publicar')));

          if (!dialogs.length) {
            return skuListVisible ? { state: 'SKU_LIST' } : { state: 'WAIT' };
          }

          // pega o primeiro dialog de publicação visível
          const d = dialogs[0];
          const tEl = d.querySelector('input[name="title"]');
          const dEl = d.querySelector('textarea[name="description"]');
          const t = (tEl && tEl.value ? tEl.value : '').trim();
          const desc = (dEl && dEl.value ? dEl.value : '').trim();

          const changed = ((t && t !== (prevTitle || '').trim()) || (desc && desc !== (prevDesc || '').trim()));
          if (changed) return { state: 'PUB' };

          // ainda é o mesmo conteúdo -> pode estar carregando ou overlay
          return { state: 'WAIT' };
        }
        """
        end = time.time() + (timeout_ms / 1000.0)
        while time.time() < end:
            try:
                res = page.evaluate(js, {"prevTitle": prev_title, "prevDesc": prev_desc})
            except Exception:
                res = None

            if res and res.get("state") == "SKU_LIST":
                return ("SKU_LIST", None)

            dlg = _pub_dialog_visible_first()
            if res and res.get("state") == "PUB" and dlg is not None:
                return ("PUB", dlg)

            # tenta limpar overlays/toasts que costumam bloquear o próximo click
            _dismiss_toast()
            _dismiss_any_dialog_mask()

            page.wait_for_timeout(200)

        return ("TIMEOUT", None)

    # =========================
    # Quantos SKUs publicar nesta rodada
    # =========================
    total_to_process = int(getattr(ctx, "selected_count", 0) or 0)
    if total_to_process <= 0:
        # fallback: processa ao menos 1 se o sistema abrir popup
        total_to_process = 1

    # espera o 1º popup aparecer
    d = None
    end_first = time.time() + 25
    while time.time() < end_first:
        d = _pub_dialog_visible_first()
        if d is not None:
            break
        page.wait_for_timeout(200)

    if d is None:
        return

    processed = 0

    while processed < total_to_process:
        _wait_pub_ready(d, timeout_ms=25000)

        # 🔔 beep SEMPRE que um popup de publicação estiver pronto
        try:
            print("\a", end="", flush=True)
        except Exception:
            pass

        # chama hook (ChatGPT + aplica description)
        try:
            hooks.on_publicacao_opened(page, d, ctx)
            print("📋 Copiei title+description para a área de transferência (on_publicacao_opened).")
        except Exception as e:
            print(f"⚠️ Falha ao copiar para clipboard: {e}")

        # qwerty: pausa manual DESABILITADA
        # print("🟡 Edite a descrição e clique em 'Continuar automação'...")
        # ok = wait_user_continue(page, timeout_minutes=timeout_minutos_usuario)
        # if not ok:
        #     print("⚠️ Timeout aguardando usuário.")
        #     page.wait_for_timeout(30 * 60 * 1000)
        #     return

        print("▶️ Auto-continue habilitado (qwerty). Publicando automaticamente...")

        prev_title, prev_desc = _get_title_desc(d)

        # Publicar (com micro tentativas e limpeza de overlay)
        pub_btn = d.locator('button:has-text("Publicar")').first
        clicked = False
        last_err = None
        for _ in range(3):
            try:
                pub_btn.click(timeout=8000)
                clicked = True
                break
            except Exception as e:
                last_err = e
                _dismiss_toast()
                _dismiss_any_dialog_mask()
                page.wait_for_timeout(200)

        if not clicked:
            raise RuntimeError(f"Não consegui clicar em 'Publicar': {last_err}")

        print("✅ Cliquei em 'Publicar'.")

        processed += 1
        try:
            hooks.on_publicacao_after_publish(page, ctx)
        except Exception:
            pass
        print(f"➡️ Publicação concluída para {processed} SKU(s).")

        if processed >= total_to_process:
            break

        # depois de publicar, quase sempre aparece toast/overlay — tenta limpar
        _dismiss_toast()
        _dismiss_any_dialog_mask()

        # espera próximo popup (ou atualização de conteúdo)
        st, nd = _wait_next_or_updated_pub(prev_title, prev_desc, timeout_ms=60000)
        if st != "PUB" or nd is None:
            # se voltou para lista antes da hora, não fecha a lista aqui (diagnóstico)
            break

        d = nd
        page.wait_for_timeout(150)

    # =========================
    # Fechar lista de SKUs
    # =========================
    def close_sku_list_dialog():
        try:
            btn = sku_dialog.locator('button[aria-label="Fechar"]').first
            if btn.count() > 0:
                btn.wait_for(state="visible", timeout=8000)
                btn.click()
                try:
                    sku_dialog.wait_for(state="hidden", timeout=15000)
                except Exception:
                    sku_dialog.wait_for(state="detached", timeout=15000)
                print("🧾 Fechei o popup da lista de SKUs.")
                return True
        except Exception:
            pass

        try:
            dlg = page.locator('div[role="dialog"][aria-modal="true"]:has(tbody.p-datatable-tbody)').first
            if dlg.count() == 0:
                return False
            btn = dlg.locator('button[aria-label="Fechar"]').first
            btn.wait_for(state="visible", timeout=8000)
            btn.click()
            try:
                dlg.wait_for(state="hidden", timeout=15000)
            except Exception:
                dlg.wait_for(state="detached", timeout=15000)
            print("🧾 Fechei o popup da lista de SKUs (fallback).")
            return True
        except Exception:
            return False

    if not close_sku_list_dialog():
        print("⚠️ Não consegui fechar automaticamente a lista de SKUs.")

def run():
    if not BASE_URL:
        raise SystemExit("Defina a variável de ambiente BASE_URL")

    search_term, start_page = prompt_user_inputs()
    print(f"\n🔎 Termo escolhido: {search_term}")
    print(f"📄 Página inicial: {start_page}\n")

    hooks = MyHooks()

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
        new_page.wait_for_timeout(1200)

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
        new_page.wait_for_timeout(2500)

        if start_page > 1:
            print(f"\nIndo para a página {start_page} antes de varrer...")
            ok = go_to_page_number(new_page, start_page)
            if not ok:
                print("⚠️ Não consegui chegar na página solicitada. Vou continuar da página atual.")

        while True:
            print("\nVarrendo cards DISPONÍVEIS...")
            
            # espera o count estabilizar
            prev = -1
            stable_rounds = 0
            while stable_rounds < 5:
                cur = new_page.locator("div.col-span-2.ng-star-inserted").count()
                if cur == prev:
                    stable_rounds += 1
                else:
                    stable_rounds = 0
                    prev = cur
                new_page.wait_for_timeout(200)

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


                # 🔒 PROTEÇÃO: popup abriu sem SKUs
                if row_count == 0:
                    print("⚠️ Popup de SKUs aberto, mas nenhum SKU encontrado. Fechando popup e seguindo...")
                    try:
                        close_btn = sku_dialog.locator('button[aria-label="Fechar"]').first
                        close_btn.wait_for(state="visible", timeout=8000)
                        close_btn.click()
                        sku_dialog.wait_for(state="hidden", timeout=15000)
                    except Exception as e:
                        print(f"⚠️ Falha ao fechar popup de SKUs vazio: {e}")
                    new_page.wait_for_timeout(300)
                    continue  # volta para o próximo azulejo

                new_page.wait_for_timeout(200)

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
                    new_page.wait_for_timeout(150)

                if selected == 0:
                    print("Nenhuma linha elegível. Fechando popup e indo para o próximo card...")
                    try:
                        close_btn = sku_dialog.locator('button[aria-label="Fechar"]').first
                        close_btn.click()
                        sku_dialog.wait_for(state="hidden", timeout=15000)
                    except Exception:
                        pass
                    new_page.wait_for_timeout(200)
                    continue

                print(f"Selecionados {selected}. Clicando no botão 'Anunciar ({selected})'...")
                new_page.wait_for_timeout(200)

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
                new_page.wait_for_timeout(200)

                print("No popup 'Selecionar Contas': clicando 'Selecionar Todas'...")
                selecionar_todas_btn = accounts_dialog.locator('button:has-text("Selecionar Todas")').first
                selecionar_todas_btn.wait_for(state="visible", timeout=15000)
                selecionar_todas_btn.click()
                new_page.wait_for_timeout(200)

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

                # ✅ contexto por card/rodada
                ctx = PublicationContext(sku=sku, tile_title=title, selected_count=selected)

                # ✅ processa 1..N popups "Publicação" (e fecha a lista de SKUs no fim)
                handle_publicacao_loop(new_page, sku_dialog, hooks, ctx, timeout_minutos_usuario=30)

                print("🔁 Finalizei publicação(ões) e fechei a lista de SKUs. Indo para o próximo azuleijo...")
                new_page.wait_for_timeout(250)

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
            try:
                new_page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            new_page.wait_for_timeout(800)

        print("\n🟡 Browser ficará aberto por 30 minutos para depuração.")
        new_page.wait_for_timeout(30 * 60 * 1000)


if __name__ == "__main__":
    run()