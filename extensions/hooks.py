from __future__ import annotations
from dataclasses import dataclass

@dataclass
class PublicationContext:
    sku: str
    tile_title: str
    selected_count: int

class Hooks:
    def before_login(self) -> None:
        pass

    def after_login(self) -> None:
        pass

    def on_publicacao_open(self, page, pub_dialog, ctx: PublicationContext) -> None:
        """Chamado assim que o popup de publicação for detectado (antes de esperar hidratação)."""
        pass

    def on_publicacao_opened(self, page, pub_dialog, ctx: PublicationContext) -> None:
        pass

    def on_publicacao_before_wait_user(self, page, pub_dialog, ctx: PublicationContext) -> None:
        pass

    def on_publicacao_after_publish(self, page, ctx: PublicationContext) -> None:
        pass