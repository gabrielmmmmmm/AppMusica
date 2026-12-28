"""Diálogo de enriquecimento online (proposta → autorização do usuário).

Mostra cada campo sugerido com o valor atual, o sugerido e a fonte.
O usuário marca o que quer aplicar: campos vazios vêm marcados, campos
já preenchidos só vêm marcados se a configuração
``enrich_overwrite_manual`` estiver ativa (nunca sobrescrevemos dados
manuais sem autorização).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...services.enrichment_service import (
    EnrichmentProposal,
    EnrichmentService,
    FieldProposal,
)
from ...services.settings_service import SettingsService
from .. import icons, theme

logger = logging.getLogger(__name__)

MAX_PREVIEW = 300  # caracteres exibidos por valor sugerido


class EnrichmentDialog(QDialog):
    """Proposta de enriquecimento com autorização campo a campo."""

    def __init__(self, window, proposal: EnrichmentProposal,
                 parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._proposal = proposal
        self._checks: dict[str, QCheckBox] = {}
        self._apply_button: QPushButton | None = None

        self.setWindowTitle("Enriquecimento online")
        self.setMinimumSize(720, 480)
        self.setModal(True)
        self._build_ui()

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel(self._proposal.entity_title)
        title.setObjectName("pageTitle")
        kind = "álbum" if self._proposal.entity == "album" else "artista"
        subtitle = QLabel(
            f"Sugestões encontradas online para este {kind}. Marque os "
            "campos que deseja aplicar — nada é gravado sem a sua "
            "autorização."
        )
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        columns = QVBoxLayout(body)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(8)

        overwrite_allowed = bool(
            SettingsService().get("enrich_overwrite_manual", False)
        )
        for item in self._proposal.fields:
            columns.addWidget(self._build_field_row(item, overwrite_allowed))
        columns.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        note = QLabel(
            "Fontes: MusicBrainz, Cover Art Archive e Wikipédia. Dados "
            "nunca são inventados — se a consulta falhar, nada é sugerido."
        )
        note.setObjectName("pageSubtitle")
        note.setWordWrap(True)
        root.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        apply_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        apply_button.setText("Aplicar selecionados")
        self._apply_button = apply_button
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            "Cancelar"
        )
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._update_apply_button()

    def _build_field_row(self, item: FieldProposal,
                         overwrite_allowed: bool) -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)

        # campo já preenchido: só vem marcado com autorização prévia
        checked = item.selected and (item.is_new or overwrite_allowed)

        top = QHBoxLayout()
        check = QCheckBox(item.label)
        check.setChecked(checked)
        check.stateChanged.connect(self._update_apply_button)
        self._checks[item.key] = check
        top.addWidget(check)
        top.addStretch(1)
        source = QLabel(item.source)
        source.setObjectName("pageSubtitle")
        top.addWidget(source)
        layout.addLayout(top)

        current_text = item.current.strip() or "(vazio)"
        if len(current_text) > 120:
            current_text = current_text[:117] + "…"
        suggested = item.suggested
        if len(suggested) > MAX_PREVIEW:
            suggested = suggested[: MAX_PREVIEW - 1] + "…"
        suggested = suggested.replace("\n", " ").strip()

        values = QHBoxLayout()
        values.setSpacing(8)
        current_label = QLabel(f"Atual: {current_text}")
        current_label.setObjectName("pageSubtitle")
        current_label.setWordWrap(True)
        arrow = QLabel("→")
        arrow.setObjectName("pageSubtitle")
        suggested_label = QLabel(f"Sugerido: {suggested}")
        suggested_label.setWordWrap(True)
        values.addWidget(current_label, 1)
        values.addWidget(arrow)
        values.addWidget(suggested_label, 2)
        layout.addLayout(values)

        if item.source_url:
            link_row = QHBoxLayout()
            open_button = QPushButton("Abrir fonte")
            open_button.setIcon(
                icons.icon("globe", theme.color("text_muted"), 14)
            )
            open_button.setCursor(Qt.CursorShape.PointingHandCursor)
            open_button.clicked.connect(
                lambda _checked=False, url=item.source_url: self._open_url(url)
            )
            link_row.addWidget(open_button)
            link_row.addStretch(1)
            layout.addLayout(link_row)
        return frame

    # ------------------------------------------------------------ ações

    def _update_apply_button(self, _state: int | None = None) -> None:
        if self._apply_button is not None:
            self._apply_button.setEnabled(
                any(check.isChecked() for check in self._checks.values())
            )

    def _apply(self) -> None:
        for key, check in self._checks.items():
            for item in self._proposal.fields:
                if item.key == key:
                    item.selected = bool(check.isChecked())
        try:
            values = self._proposal.selected_values()
            changed = EnrichmentService().apply(self._proposal, values)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao aplicar enriquecimento")
            QMessageBox.critical(self, "Erro", f"Falha ao aplicar:\n{exc}")
            return
        self._window.show_message(
            f"{changed} campo(s) atualizado(s) pelo enriquecimento online"
        )
        self._window.notify_data_changed("enrichment")
        self.accept()

    @staticmethod
    def _open_url(url: str) -> None:
        QDesktopServices.openUrl(QUrl(url))

    # ------------------------------------------------------------ API

    def proposal(self) -> EnrichmentProposal:
        """Proposta com as seleções feitas pelo usuário."""
        for key, check in self._checks.items():
            for item in self._proposal.fields:
                if item.key == key:
                    item.selected = bool(check.isChecked())
        return self._proposal


def run_enrichment(window, entity: str, entity_id: int,
                   parent: QWidget | None = None) -> bool:
    """Consulta online, mostra a proposta e aplica o autorizado.

    Retorna True se algo foi aplicado. Erros de rede viram mensagem
    amigável (nenhum dado é inventado).
    """
    from ...services.enrichment.clients import EnrichmentError

    try:
        service = EnrichmentService()
        if entity == "album":
            proposal = service.propose_album(entity_id)
        else:
            proposal = service.propose_artist(entity_id)
    except EnrichmentError as exc:
        window.show_message(str(exc), 5000)
        QMessageBox.information(
            parent or window,
            "Sem conexão",
            f"{exc}\n\nVerifique a internet e tente novamente. "
            "Nada foi alterado na coleção.",
        )
        return False

    if not proposal.has_fields:
        QMessageBox.information(
            parent or window,
            "Enriquecimento online",
            "Nenhuma novidade encontrada online para este registro.\n\n"
            "Os dados da coleção já estão completos ou as fontes não "
            "retornaram resultados.",
        )
        return False

    dialog = EnrichmentDialog(window, proposal, parent=parent)
    return bool(dialog.exec())
