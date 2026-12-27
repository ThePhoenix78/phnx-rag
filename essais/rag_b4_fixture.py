"""Deux routeurs, un fichier éphémère commun et neuf pour chaque test."""
import pytest

@pytest.fixture(autouse=True)
def isolated_rag_keys(tmp_path, monkeypatch):
    from rag_cles import KeyStore
    # Les deux KeyStore sont capturés par les routes FastAPI à l'import.
    # Rediriger le stockage conserve entièrement le code de sérialisation et les verrous.
    def set_path(obj, value):
        obj.__dict__["path"] = value
    monkeypatch.setattr(KeyStore, "path", property(lambda obj: str(tmp_path / "knowledge-keys.json"), set_path), raising=False)
