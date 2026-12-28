# Music Collection Manager

Aplicativo desktop para organizar coleções musicais em **CDs e HDs** —
interface moderna (estilo Spotify/MusicBee), dados locais e exportáveis.

- **Python 3.11+** (testado com 3.12) · **PySide6** (Qt6) · **SQLite**
- **SQLAlchemy + Alembic** (ORM e migrações) · **Mutagen** (metadados)
- **Pillow** (capas) · **httpx** (enriquecimento online) · **openpyxl** (Excel)

## Recursos

| Área | O que faz |
| --- | --- |
| Dashboard | totais da coleção, gráficos de artistas/gêneros/anos e atividade recente |
| Biblioteca | tabela/lista/cartões, busca sem acento, ordenação, paginação, colunas configuráveis, favoritos em lote |
| Artistas / Álbuns / Gêneros | grade com detalhe, biografia, faixas, favoritos |
| CDs e HDs | inventário com ocupação, localização, desvinculação segura de músicas |
| Pesquisa avançada | filtros combinados, buscas salvas e histórico |
| Enriquecimento online | MusicBrainz + Cover Art Archive + Wikipédia **com autorização campo a campo** e cache local — nada é inventado ou sobrescrito sem você permitir |
| Importar / Exportar | CSV e Excel, com preview e validação por linha antes de gravar |
| Backup | manual e automático na saída, verificação de integridade e restauração com backup de segurança |
| Relatórios | músicas por artista/gênero/ano, ocupação de CDs/HDs, duração total |
| Configurações | tema escuro/claro, paginação, enriquecimento, backups, caminhos dos dados |

## Instalação

```powershell
python -m pip install -r requirements.txt
```

## Execução

```powershell
python main.py
```

Os dados ficam em:

- Windows: `%LOCALAPPDATA%\MusicCollectionManager\`
  (`music_collection.db`, `covers/`, `backups/`, `cache/`, `logs/`)
- Linux: `~/.local/share/MusicCollectionManager/`

## Testes

```powershell
# suíte completa (58 testes, banco temporário por teste)
python -m pytest

# teste de interface offscreen (todas as 10 páginas + capturas)
python tools/smoke_test.py
```

## Build do executável (PyInstaller)

```powershell
python -m pip install pyinstaller
pyinstaller --noconfirm MusicCollectionManager.spec
```

O executável fica em `dist/MusicCollectionManager/MusicCollectionManager.exe`
(ona dir — inicia rápido; os assets ficam em `_internal/assets`).

## Estrutura

```
app/
  core/        config, caminhos, logs
  database/    engine SQLite, modelos, migrações (Alembic)
  repositories consultas (SQLAlchemy) e cards de exibição
  services/    regras de negócio (CRUD, busca, backup, enriquecimento…)
  ui/          páginas, diálogos, tema e ícones (Qt)
assets/        ícones e temas SVG
alembic/       migrações do schema
tests/         suíte pytest (banco isolado por teste)
tools/         smoke test de interface e utilitários
```

## Decisões importantes

- **Nunca sobrescrever dados manuais sem autorização** — o enriquecimento
  online mostra valor atual × sugerido × fonte e só grava o que você marcar.
- **Nada destrutivo implícito** — excluir álbum/CD/HD/gênero mantém as
  músicas (desvincula); excluir artista com músicas é bloqueado.
- **Buscas sem distinção de acento/caixa** — função SQL registrada
  `normlower` ("aguas" encontra "Águas").
- **Sem conexão, sem invenção** — falha de rede vira mensagem amigável e a
  coleção permanece intacta.
