"""Teste offscreen da Etapa 7a: página de artistas + diálogo."""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database.connection import init_db, reset_engine, session_scope

init_db()

# --- seed ---
from app.database.models import Album, Artist, Song

with session_scope() as s:
    a1 = Artist(name="Elis Regina", country="Brasil", formation_year=1965,
                biography="Cantora brasileira.")
    a2 = Artist(name="Tom Jobim", country="Brasil")
    s.add_all([a1, a2])
    s.flush()
    s.add(Album(artist_id=a1.id, title="Elis & Tom", release_year=1974))
    s.flush()
    s.add(Song(title="Águas de Março", artist_id=a1.id))
    s.add(Song(title="Corcovado", artist_id=a2.id))
    s.add(Song(title="Sina", artist_id=a1.id))

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

app = QApplication(sys.argv)
from app.ui import theme

theme.apply_theme(app, "dark")

# auto-resposta dos diálogos modais
INFO: list[str] = []
QMessageBox.warning = staticmethod(
    lambda *a, **k: QMessageBox.StandardButton.Yes
)
QMessageBox.information = staticmethod(
    lambda *a, **k: INFO.append(str(a[2] if len(a) > 2 else "")) or
    QMessageBox.StandardButton.Ok
)
QMessageBox.question = staticmethod(
    lambda *a, **k: QMessageBox.StandardButton.Yes
)


class FakeWindow(QMainWindow):
    data_changed = Signal(str)
    theme_changed = Signal()

    def __init__(self):
        super().__init__()
        self._pages = {}
        self.navigated = None

    def show_message(self, text, timeout=3000):
        pass

    def notify_data_changed(self, entity="all"):
        self.data_changed.emit(entity)

    def navigate(self, page_id):
        self.navigated = page_id


messages = []
fwin = FakeWindow()
fwin.show_message = lambda text, timeout=3000: messages.append(text)

from app.ui.artists.artists_page import ArtistsPage

page = ArtistsPage(fwin)
page.refresh()
print("cards:", [(c.name, c.song_count, c.album_count) for c in page._cards])
assert len(page._cards) == 2, "esperava 2 artistas"
elis = next(c for c in page._cards if c.name == "Elis Regina")
assert elis.song_count == 2 and elis.album_count == 1, "contagens erradas"

# busca
page._search_edit.setText("jobim")
page._apply_search()
print("busca 'jobim' ->", [c.name for c in page._cards])
assert len(page._cards) == 1
page._search_edit.setText("")
page._apply_search()

# detalhe
page.open_artist(elis.id)
print("detalhe:", page._detail_name.text(), "|", page._detail_meta.text())
print("bio:", page._detail_bio.toPlainText())
print("álbuns:", [page._detail_albums.item(i).text()
                  for i in range(page._detail_albums.count())])
assert page._detail_name.text() == "Elis Regina"
assert "2 música(s)" in page._detail_meta.text()
assert "desde 1965" in page._detail_meta.text()
assert page._detail_albums.count() == 1
assert page._stack.currentWidget() is page._detail

# favoritar pelo detalhe
page._toggle_favorite()
with session_scope() as s:
    artist = s.get(Artist, elis.id)
    print("favorito:", artist.favorite)
    assert artist.favorite is True
assert page._btn_favorite.text() == "Remover favorito"

# "ver músicas" navega para a biblioteca com filtro
page._view_songs()
assert fwin.navigated == "library"
print("navegação p/ biblioteca ok")

# excluir artista COM vínculos → bloqueado com mensagem amigável
INFO.clear()
ok = page._delete_artist(elis.id)
print("exclusão bloqueada ->", ok, "| msg:", INFO)
assert ok is False
assert INFO and "vinculados" in INFO[0], "mensagem de bloqueio ausente"
with session_scope() as s:
    assert s.get(Artist, elis.id) is not None, "artista não deveria ser excluído"

# excluir artista SEM vínculos → ainda bloqueado (tem 1 música)
from app.services.music_service import MusicService

svc = MusicService()
svc.create_song({"title": "Aviãozinho", "artist_name": "Artista Solto"})
INFO.clear()
with session_scope() as s:
    from app.database.models import Artist as _A

    solo_id = s.query(_A).filter(_A.name == "Artista Solto").one().id
ok = page._delete_artist(solo_id)
assert ok is False and INFO, "artista com música deveria ser bloqueado"

# diálogo de artista: criação
from app.ui.dialogs.artist_dialog import ArtistDialog

dlg = ArtistDialog(fwin, artist_id=None)
dlg._name.setText("Chico Buarque")
dlg._country.setText("Brasil")
dlg._save()
with session_scope() as s:
    from app.database.models import Artist as _A

    names = [a.name for a in s.query(_A).all()]
    chico_id = s.query(_A).filter(_A.name == "Chico Buarque").one().id
print("artistas:", names)
assert "Chico Buarque" in names

# diálogo: edição
dlg2 = ArtistDialog(fwin, artist_id=chico_id)
assert dlg2._name.text() == "Chico Buarque"
dlg2._country.setText("Brasil (SP)")
dlg2._save()
with session_scope() as s:
    from app.database.models import Artist as _A

    a = s.get(_A, chico_id)
    print("editado:", a.name, "|", a.country)
    assert a.country == "Brasil (SP)"

# nome duplicado bloqueado
dlg3 = ArtistDialog(fwin, artist_id=None)
dlg3._name.setText("elis regina")   # sem acento/caixa diferente
INFO.clear()
QMessageBox.warning = staticmethod(
    lambda *a, **k: INFO.append(str(a[2])) or QMessageBox.StandardButton.Ok
)
dlg3._save()
print("duplicado ->", INFO)
assert INFO and "Já existe" in INFO[0]
with session_scope() as s:
    count = s.query(Artist).filter(Artist.name == "Elis Regina").count()
    assert count == 1, "duplicado com acento diferente foi criado"

reset_engine()
shutil.rmtree(os.environ["LOCALAPPDATA"], ignore_errors=True)
print("ETAPA 7A OK")
