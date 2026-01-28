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
    tbody.wait_for(state="attached", timeout=timeout_ms)

    rows = dialog_locator.locator("tbody.p-datatable-tbody tr")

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

def handle_publicacao_loop(page, sku_dialog, hooks, ctx, timeout_minutos_usuario=30):
    """
    Processa exatamente ctx.selected_count publicações.
    Suporta 2 comportamentos do sistema após "Publicar":
      (A) fecha o popup e abre outro (novo dialog)
      (B) NÃO fecha; reaproveita o mesmo dialog e só troca o conteúdo (title/description)
    """

    import time

    # -------- helpers --------
    def _pub_dialogs_visible_all():
        sel = (
            'div[role="dialog"][aria-modal="true"]'
            ':has(input[name="title"])'
            ':has(textarea[name="description"])'
            ':has(button:has-text("Publicar"))'
            ':visible'
        )
        return page.locator(sel)

    def _pub_dialog_visible_first():
        ds = _pub_dialogs_visible_all()
        d = ds.first
        return d if ds.count() > 0 else None

    def _dlg_id(dlg):
        try:
            return dlg.get_attribute("id") or ""
        except Exception:
            return ""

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

        # aguarda title/desc existirem de verdade (evita copiar antes de hidratar)
        end = time.time() + (timeout_ms / 1000.0)
        while time.time() < end:
            t, d = _get_title_desc(dlg)
            if t or d:
                return
            page.wait_for_timeout(150)

    def _close_sku_list_dialog():
        # tenta fechar o sku_dialog recebido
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

        # fallback: acha qualquer dialog com tbody da lista de SKUs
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

    def _wait_next_or_updated_after_publish(prev_dialog_id: str, prev_title: str, prev_desc: str, timeout_ms=45000):
        """
        Retorna:
          - ('NEW', dlg) se apareceu outro dialog (id diferente)
          - ('UPDATED', dlg) se o MESMO dialog manteve-se visível mas title/desc mudou
          - ('END', None) se nenhum popup de publicação ficou disponível no tempo
        """
        js = r"""
        ({ prevId, prevTitle, prevDesc }) => {
          const isVisible = (el) => !!(el && el.offsetParent !== null);

          const dialogs = Array.from(document.querySelectorAll('div[role="dialog"][aria-modal="true"]'))
            .filter(isVisible)
            .filter(el => el.querySelector('input[name="title"]') && el.querySelector('textarea[name="description"]') && Array.from(el.querySelectorAll('button')).some(b => (b.textContent || '').includes('Publicar')));

          if (!dialogs.length) return { state: 'END', id: null };

          // se existir algum dialog com id diferente do anterior, preferir ele
          const other = dialogs.find(el => (el.id || '') && (el.id || '') !== (prevId || ''));
          if (other) return { state: 'NEW', id: other.id || null };

          // caso só exista o mesmo dialog, verificar se o conteúdo mudou de fato
          const same = dialogs.find(el => (el.id || '') === (prevId || '')) || dialogs[0];
          const tEl = same.querySelector('input[name="title"]');
          const dEl = same.querySelector('textarea[name="description"]');
          const t = (tEl && tEl.value ? tEl.value : '').trim();
          const d = (dEl && dEl.value ? dEl.value : '').trim();

          // mudou (e não está vazio)
          const changed = ((t && t !== (prevTitle || '').trim()) || (d && d !== (prevDesc || '').trim()));
          if (changed) return { state: 'UPDATED', id: same.id || null };

          return { state: 'WAIT', id: same.id || null };
        }
        """

        end = time.time() + (timeout_ms / 1000.0)
        while time.time() < end:
            try:
                res = page.evaluate(js, {"prevId": prev_dialog_id, "prevTitle": prev_title, "prevDesc": prev_desc})
            except Exception:
                res = None

            if res and res.get("state") in ("NEW", "UPDATED", "END"):
                st = res["state"]
                did = res.get("id") or ""

                if st == "END":
                    return ("END", None)

                # localizar pelo id retornado (se vier vazio, cai no first)
                if did:
                    dlg = page.locator(f'#{did}').first
                    if dlg.count() > 0:
                        return (st, dlg)

                dlg = _pub_dialog_visible_first()
                if dlg is not None:
                    return (st, dlg)

            page.wait_for_timeout(200)

        # timeout
        dlg = _pub_dialog_visible_first()
        if dlg is None:
            return ("END", None)
        return ("UPDATED", dlg)

    # -------- início --------
    total_to_process = int(getattr(ctx, "selected_count", 0) or 0)
    if total_to_process <= 0:
        return

    # espera o 1º popup de publicação
    d = None
    end_first = time.time() + 25
    while time.time() < end_first:
        d = _pub_dialog_visible_first()
        if d is not None:
            break
        page.wait_for_timeout(250)

    if d is None:
        return

    processed = 0

    while processed < total_to_process:
        # 🔔 sinaliza assim que o popup foi detectado (não depende de hidratação)
        try:
            hooks.on_publicacao_open(page, d, ctx)
        except Exception:
            pass

        _wait_pub_ready(d, timeout_ms=25000)

        # ✅ copiar quando o popup estiver realmente pronto
        try:
            hooks.on_publicacao_opened(page, d, ctx)
            print("📋 Copiei title+description para a área de transferência (on_publicacao_opened).")
        except Exception as e:
            print(f"⚠️ Falha ao copiar para clipboard: {e}")

        # reset flag
        try:
            page.evaluate("() => { window.__pw_resume = false; }")
        except Exception:
            pass

        # qwerty: pausa manual desativada temporariamente
        # print("🟡 Edite a descrição e clique em 'Continuar automação'...")
        # ok = wait_user_continue(page, timeout_minutes=timeout_minutos_usuario)
        # if not ok:
        #     print("⚠️ Timeout aguardando usuário.")
        #     page.wait_for_timeout(30 * 60 * 1000)
        #     return
        print("▶️ Auto-continue habilitado (qwerty). Publicando automaticamente...")
        
        prev_id = _dlg_id(d)
        prev_title, prev_desc = _get_title_desc(d)

        # Publicar
        d.locator('button:has-text("Publicar")').first.click()
        print("✅ Cliquei em 'Publicar'.")

        processed += 1
        try:
            hooks.on_publicacao_after_publish(page, ctx)
        except Exception:
            pass
        print(f"➡️ Publicação concluída para {processed} SKU(s).")

        # ✅ regra: se este foi o ÚLTIMO SKU selecionado, para e fecha a lista
        if processed >= total_to_process:
            break

        # espera próximo popup OU o mesmo popup atualizar conteúdo
        st, nd = _wait_next_or_updated_after_publish(prev_id, prev_title, prev_desc, timeout_ms=60000)
        if st == "END" or nd is None:
            break

        d = nd
        # loop continua e vai recapturar/copiar do popup atual

    # fim: fecha lista de SKUs e retorna ao fluxo
    _close_sku_list_dialog()

def load_all_tiles_on_current_page(page, timeout_ms=60000, poll_ms=600, stable_rounds=4):
    """
    Faz scroll até carregar TODAS as linhas/azulejos da página atual (lazy load/infinite list).
    Para quando a quantidade de cards estabiliza por alguns ciclos.
    """
    cards_sel = "div.col-span-2.ng-star-inserted"

    end = time.time() + (timeout_ms / 1000.0)
    last_count = -1
    stable = 0

    # garante que existe pelo menos 1 card antes de começar
    try:
        page.locator(cards_sel).first.wait_for(state="visible", timeout=15000)
    except Exception:
        return

    while time.time() < end:
        count_now = page.locator(cards_sel).count()

        if count_now == last_count and count_now > 0:
            stable += 1
            if stable >= stable_rounds:
                break
        else:
            stable = 0
            last_count = count_now

        # scroll para forçar carregar próximas linhas
        try:
            page.evaluate("() => window.scrollBy(0, Math.max(800, window.innerHeight));")
        except Exception:
            pass

        page.wait_for_timeout(poll_ms)

    # volta pro topo pra evitar “perder” botões/elementos
    try:
        page.evaluate("() => window.scrollTo(0, 0);")
    except Exception:
        pass
    page.wait_for_timeout(300)   



def _page_can_scroll_more(page) -> bool:
    try:
        return bool(
            page.evaluate(
                """() => {
                    const doc = document.documentElement;
                    const scrollTop = window.scrollY || doc.scrollTop || 0;
                    const clientH = window.innerHeight || doc.clientHeight || 0;
                    const scrollH = doc.scrollHeight || 0;
                    return (scrollTop + clientH) < (scrollH - 8);
                }"""
            )
        )
    except Exception:
        return False


def _page_scroll_step(page, step_px=900):
    try:
        page.evaluate("(px) => window.scrollBy(0, px)", step_px)
    except Exception:
        pass
    page.wait_for_timeout(350)


def _find_next_unprocessed_available_announce_btn(page):
    # pega o próximo botão "Anunciar" de card DISPONÍVEL que ainda não foi processado (data-processed != true)
    # (o paint_button_red já marca data-processed="true" no botão)
    btn = page.locator(
        'div.col-span-2.ng-star-inserted:has(p-tag.p-tag-success) '
        'button:has-text("Anunciar"):not([data-processed="true"])'
    ).first

    if btn.count() > 0:
        return btn
    return None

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

        # ✅ evita o "30s default" em ações/locators que ficarem sem timeout explícito
        new_page.set_default_timeout(8000)
        try:
            new_page.set_default_navigation_timeout(20000)
        except Exception:
            pass

        new_page.wait_for_load_state("domcontentloaded")
        new_page.wait_for_load_state("networkidle")
        new_page.wait_for_timeout(250)

        print("Clicando na imagem RUFATO...")
        rufato_img = new_page.locator('img[alt="RUFATO"]').first
        rufato_img.wait_for(state="visible", timeout=15000)
        rufato_img.scroll_into_view_if_needed(timeout=8000)
        rufato_img.click(timeout=8000)
        new_page.wait_for_load_state("networkidle")
        new_page.wait_for_timeout(900)

        print(f"Preenchendo Pesquisa... com {search_term}")
        new_page.locator('input[type="search"][placeholder="Pesquisa..."]').first.fill(search_term)

        print("Limpando Filtros Especiais (se houver)...")
        clear_icon = new_page.locator(".p-select-clear-icon").first
        try:
            clear_icon.wait_for(state="visible", timeout=2000)
            clear_icon.click(timeout=4000)
        except PWTimeoutError:
            pass

        print("Clicando no botão de busca...")
        new_page.locator('button:has(i.pi.pi-search)').first.click(timeout=8000)
        new_page.wait_for_load_state("networkidle")
        new_page.wait_for_timeout(900)

        if start_page > 1:
            print(f"\nIndo para a página {start_page} antes de varrer...")
            ok = go_to_page_number(new_page, start_page)
            if not ok:
                print("⚠️ Não consegui chegar na página solicitada. Vou continuar da página atual.")

        while True:
            print("\nVarrendo cards DISPONÍVEIS...")
            new_page.wait_for_selector('div.grid.grid-cols-12.gap-3.p-4', timeout=15000)

            # garante que está no topo antes de começar a varrer
            try:
                new_page.evaluate("() => window.scrollTo(0, 0)")
            except Exception:
                pass
            new_page.wait_for_timeout(250)

            processed_this_page = 0

            while True:
                btn = _find_next_unprocessed_available_announce_btn(new_page)

                if btn is None:
                    if _page_can_scroll_more(new_page):
                        _page_scroll_step(new_page, 1000)
                        continue
                    break

                card = btn.locator('xpath=ancestor::div[contains(@class,"col-span-2")][1]')
                sku = safe_text(card.locator("span.text-lg").first)
                title = safe_text(card.locator("div.text-center.font-bold.text-lg span").first)

                paint_button_red(btn)

                print(f"\n[{processed_this_page}] DISPONÍVEL -> clicando 'Anunciar' | SKU={sku} | {title}")

                try:
                    btn.wait_for(state="attached", timeout=4000)
                except Exception:
                    pass

                clicked = False
                last_err = None

                # ✅ reduz o "travamento" no último azuleijo:
                # retries continuam, mas com timeouts menores e sem esperar 30s em scroll/click
                for attempt in range(3):
                    try:
                        try:
                            btn.scroll_into_view_if_needed(timeout=4000)
                        except Exception:
                            try:
                                new_page.evaluate("() => window.scrollBy(0, 900)")
                            except Exception:
                                pass
                            new_page.wait_for_timeout(150)

                        btn.wait_for(state="visible", timeout=4000)
                        btn.click(timeout=4000)
                        clicked = True
                        break
                    except Exception as e:
                        last_err = e
                        btn = _find_next_unprocessed_available_announce_btn(new_page)
                        if btn is None:
                            break
                        new_page.wait_for_timeout(200)

                if not clicked:
                    print(f"⚠️ Não consegui clicar no botão 'Anunciar' após retries: {last_err}")
                    try:
                        paint_button_red(btn)
                    except Exception:
                        pass
                    processed_this_page += 1
                    continue

                sku_dialog = new_page.locator('div[role="dialog"][aria-modal="true"]').first
                rows, row_count = wait_sku_table_loaded(new_page, sku_dialog, timeout_ms=25000)

                new_page.wait_for_timeout(150)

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
                    checkbox.click(timeout=4000)
                    selected += 1
                    print(f" - Linha {r}: CHECK marcado")
                    new_page.wait_for_timeout(120)

                if selected == 0:
                    print("Nenhuma linha elegível. Fechando popup e indo para o próximo card...")
                    try:
                        close_btn = sku_dialog.locator('button[aria-label="Fechar"]').first
                        close_btn.click(timeout=4000)
                        sku_dialog.wait_for(state="hidden", timeout=8000)
                    except Exception:
                        pass
                    new_page.wait_for_timeout(150)
                    processed_this_page += 1
                    continue

                print(f"Selecionados {selected}. Clicando no botão 'Anunciar ({selected})'...")
                new_page.wait_for_timeout(150)

                anunciar_x_btn = sku_dialog.locator('thead button:has-text("Anunciar")').first
                anunciar_x_btn.wait_for(state="visible", timeout=12000)

                if not wait_until_enabled(anunciar_x_btn, timeout_ms=15000):
                    print("⚠️ Botão 'Anunciar (X)' ainda parece desabilitado. Tentando clicar mesmo assim (fallback).")

                try:
                    anunciar_x_btn.click(timeout=8000)
                except Exception as e:
                    print(f"⚠️ Falha ao clicar 'Anunciar (X)': {e}. Indo para o modo depuração.")
                    new_page.wait_for_timeout(30 * 60 * 1000)
                    return

                accounts_dialog = new_page.locator('div[role="dialog"]:has-text("Selecionar Contas")').first
                accounts_dialog.wait_for(state="visible", timeout=15000)
                new_page.wait_for_timeout(150)

                print("No popup 'Selecionar Contas': clicando 'Selecionar Todas'...")
                selecionar_todas_btn = accounts_dialog.locator('button:has-text("Selecionar Todas")').first
                selecionar_todas_btn.wait_for(state="visible", timeout=12000)
                selecionar_todas_btn.click(timeout=8000)
                new_page.wait_for_timeout(150)

                print("Clicando 'Continuar'...")
                continuar_btn = accounts_dialog.locator('button:has-text("Continuar")').first
                continuar_btn.wait_for(state="visible", timeout=12000)

                if not wait_until_enabled(continuar_btn, timeout_ms=15000):
                    print("⚠️ 'Continuar' ainda desabilitado. Tentando clicar mesmo assim (fallback).")

                try:
                    continuar_btn.click(timeout=8000)
                except Exception as e:
                    print(f"⚠️ Falha ao clicar 'Continuar': {e}. Indo para o modo depuração.")
                    new_page.wait_for_timeout(30 * 60 * 1000)
                    return

                ctx = PublicationContext(sku=sku, tile_title=title, selected_count=selected)

                handle_publicacao_loop(new_page, sku_dialog, hooks, ctx, timeout_minutos_usuario=30)

                print("🔁 Finalizei publicação(ões) e fechei a lista de SKUs. Indo para o próximo azuleijo...")
                processed_this_page += 1
                new_page.wait_for_timeout(200)

            # terminou a página atual -> tenta ir para próxima
            try:
                new_page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
            except Exception:
                pass
            new_page.wait_for_timeout(250)

            paginator = new_page.locator("div.p-paginator").first
            if paginator.count() == 0:
                print("⚠️ Não achei paginação. Encerrando.")
                break

            try:
                paginator.scroll_into_view_if_needed(timeout=4000)
            except Exception:
                pass
            new_page.wait_for_timeout(150)

            next_btn = paginator.locator('button.p-paginator-next[aria-label="Próxima Página"]').first

            if next_btn.count() == 0:
                print("\n🏁 Cheguei ao fim (não há botão de próxima página).")
                break

            try:
                if not next_btn.is_enabled():
                    print("\n🏁 Cheguei ao fim (não há próxima página habilitada).")
                    break
            except Exception:
                pass

            cur_btn = paginator.locator('button[aria-current="page"]').first
            try:
                prev_page = int((cur_btn.inner_text() or "").strip())
            except Exception:
                prev_page = None

            print("\n➡️ Página varrida. Indo para a próxima página...")

            try:
                next_btn.scroll_into_view_if_needed(timeout=4000)
            except Exception:
                pass
            new_page.wait_for_timeout(120)

            next_btn.click(timeout=8000)

            if prev_page is not None:
                js_wait_page_change = """
                    (prev) => {
                        const el = document.querySelector('div.p-paginator button[aria-current="page"]');
                        if (!el) return false;
                        const n = parseInt((el.textContent || '').trim(), 10);
                        return Number.isFinite(n) && n !== prev;
                    }
                """
                try:
                    new_page.wait_for_function(js_wait_page_change, arg=prev_page, timeout=12000)
                except Exception:
                    pass

            # aguarda a grade da página seguinte reaparecer
            try:
                new_page.wait_for_selector('div.grid.grid-cols-12.gap-3.p-4', timeout=8000)
            except Exception:
                pass

            try:
                new_page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            new_page.wait_for_timeout(250)

        print("\n🟡 Browser ficará aberto por 30 minutos para depuração.")
        new_page.wait_for_timeout(30 * 60 * 1000)


if __name__ == "__main__":
    run()