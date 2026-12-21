"""Glossary renderings as base forms: articles and added titles (pure helpers)."""

from __future__ import annotations

import pytest

from openbooktranslation.pipeline.glossary import bare_rendering, without_article


@pytest.mark.parametrize(
    ("term", "translation", "language", "expected"),
    [
        # An added title or classifier: the original has only the name.
        ("Peiper", "Padre Peiper", "pt-BR", "Peiper"),
        ("Staubi", "Rio Staubi", "pt-BR", "Staubi"),
        ("Staubi", "o rio staubi", "pt-BR", "staubi"),
        # An added article.
        ("Anderer", "O Outro", "pt-BR", "Outro"),
        ("Anderer", "El Otro", "es", "Otro"),
        ("Stranger", "L\u2019Étranger", "fr", "Étranger"),
        ("Stranger", "L'Étranger", "fr", "Étranger"),
        # More than one word after the article: a title or a phrase keeps it.
        ("Смерть Ивана Ильича", "The Death of Ivan Ilyich", "en-US", "The Death of Ivan Ilyich"),
        ("Weißstadt", "La Ciudad Blanca", "es", "La Ciudad Blanca"),
        # The term has an article of its own: the rendering keeps one.
        ("Die Keinauge", "A Sem-Olhos", "pt-BR", "A Sem-Olhos"),
        ("The Other", "O Outro", "pt-BR", "O Outro"),
        # Nothing to change.
        ("Amelia", "Amelia", "pt-BR", "Amelia"),
        ("Schloss's Inn", "Hospedaria Schloss", "pt-BR", "Hospedaria Schloss"),
        ("Grimwood", "Bosque Sombrio", "pt-BR", "Bosque Sombrio"),
        ("Fox", "", "pt-BR", ""),
        # A word that only starts like an article, or a language without a table.
        ("Asgard", "Asgard", "pt-BR", "Asgard"),
        ("Osiris", "Osíris", "pt-BR", "Osíris"),
        ("Anderer", "O Outro", "ja", "O Outro"),
        # The term inside another word is not the term.
        ("Bar", "Barra", "pt-BR", "Barra"),
    ],
)
def test_bare_rendering(term: str, translation: str, language: str, expected: str) -> None:
    assert bare_rendering(term, translation, language) == expected


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("O Outro", "pt", "Outro"),
        ("os  Maias", "pt-PT", "Maias"),
        ("The Hobbit", "en", "Hobbit"),
        ("l\u2019Étranger", "fr-CA", "Étranger"),
        ("Der Prozess", "de", "Prozess"),
        ("O", "pt", "O"),
        ("Ostra", "pt", "Ostra"),
        ("O Outro", "ru", "O Outro"),
    ],
)
def test_without_article(text: str, language: str, expected: str) -> None:
    assert without_article(text, language) == expected
