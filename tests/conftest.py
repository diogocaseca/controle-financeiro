import os
import tempfile

# Mantém a chave de sessão dos testes fora de ~/.controle-financeiro.
os.environ.setdefault("CF_DATA_DIR", tempfile.mkdtemp(prefix="cf-testes-"))
os.environ.setdefault("CF_BACKUP_AUTOMATICO", "0")

from datetime import date

import pytest


@pytest.fixture(autouse=True)
def hoje_fixo(monkeypatch):
    """Os testes não dependem do relógio: "hoje" é sempre 15/10/2026.

    Sem isso, o login (que abre o mês atual) gera meses a mais conforme a data
    real e muda os resultados. Testes que precisam de outra data sobrescrevem.
    """
    from controle_financeiro import main, servicos
    from controle_financeiro.dinheiro import competencia

    monkeypatch.setattr(main, "comp_hoje", lambda: competencia(2026, 10))
    monkeypatch.setattr(servicos, "hoje", lambda: date(2026, 10, 15))
