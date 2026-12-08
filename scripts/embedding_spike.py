"""E17-0 spike: how well do embedding models catch omitted and added sentences?

Usage::

    uv run python scripts/embedding_spike.py --ollama bge-m3 --ollama qwen3-embedding:0.6b \\
        --onnx multilingual-e5-small --onnx paraphrase-multilingual-minilm-l12-v2

``--onnx`` needs the ``embed`` extra and downloads the model (about 130 MB) on first use;
``--ollama`` needs the model pulled (``ollama pull bge-m3``). Nothing else leaves the machine.

The corpus is a handful of short literary paragraphs in English with Portuguese and Spanish
translations (written for this script). For each paragraph and language pair, three cases are
scored with the same sentence logic as the ``meaning`` check (``qa/meaning.py``):

- **faithful**: the translation as is;
- **omission**: one translation sentence removed (the matching source sentence is the target);
- **addition**: a sentence of another paragraph's translation inserted (it is the target).

For each model the script prints the ROC AUC of telling the edited sentence from the others
(1.0: perfect; 0.5: chance), the distribution of faithful scores (p5, median) and of the edited
ones (median, p95), a suggested ``floor``/``ceiling`` for ``MODEL_BOUNDS`` and the throughput
in sentences per second. Record the results in ADR 0017.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass

from openbooktranslation.embeddings.base import Embedder, Vector, cosine
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.embeddings.ollama import OllamaEmbedder
from openbooktranslation.embeddings.onnx import OnnxEmbedder

# (English, Portuguese, Spanish): each paragraph is a list of aligned sentences.
CORPUS: list[list[tuple[str, str, str]]] = [
    [
        (
            "The old captain had not slept for three nights.",
            "O velho capitão não dormia havia três noites.",
            "El viejo capitán no había dormido en tres noches.",
        ),
        (
            "Every time he closed his eyes, he heard the bell of the drowned church.",
            "Toda vez que fechava os olhos, ouvia o sino da igreja afogada.",
            "Cada vez que cerraba los ojos, oía la campana de la iglesia ahogada.",
        ),
        (
            "At dawn he climbed to the deck and asked the boy for coffee.",
            "Ao amanhecer, subiu ao convés e pediu café ao garoto.",
            "Al amanecer subió a cubierta y le pidió café al muchacho.",
        ),
    ],
    [
        (
            "Marta kept her grandmother's letters in a tin box under the bed.",
            "Marta guardava as cartas da avó numa caixa de lata debaixo da cama.",
            "Marta guardaba las cartas de su abuela en una caja de lata debajo de la cama.",
        ),
        (
            "She had never dared to read the last one.",
            "Nunca tivera coragem de ler a última.",
            "Nunca se había atrevido a leer la última.",
        ),
        (
            "The envelope was sealed with green wax and smelled of oranges.",
            "O envelope estava lacrado com cera verde e cheirava a laranjas.",
            "El sobre estaba sellado con cera verde y olía a naranjas.",
        ),
    ],
    [
        (
            "The train stopped in the middle of the plain for no reason at all.",
            "O trem parou no meio da planície sem motivo algum.",
            "El tren se detuvo en medio de la llanura sin ninguna razón.",
        ),
        (
            "Nobody got off, and nobody seemed surprised.",
            "Ninguém desceu, e ninguém pareceu surpreso.",
            "Nadie bajó, y nadie pareció sorprendido.",
        ),
        (
            "Outside, a single horse watched the windows with patient eyes.",
            "Lá fora, um único cavalo observava as janelas com olhos pacientes.",
            "Afuera, un solo caballo miraba las ventanas con ojos pacientes.",
        ),
    ],
    [
        (
            "The library closed at nine, but the lights stayed on until midnight.",
            "A biblioteca fechava às nove, mas as luzes ficavam acesas até a meia-noite.",
            "La biblioteca cerraba a las nueve, pero las luces seguían encendidas"
            " hasta la medianoche.",
        ),
        (
            "The night guard said he could hear pages turning in the empty rooms.",
            "O vigia noturno dizia ouvir páginas sendo viradas nas salas vazias.",
            "El vigilante nocturno decía oír páginas pasando en las salas vacías.",
        ),
        (
            "No one believed him until the director found a book on her desk.",
            "Ninguém acreditou nele até a diretora encontrar um livro sobre a mesa.",
            "Nadie le creyó hasta que la directora encontró un libro sobre su escritorio.",
        ),
    ],
    [
        (
            "In winter the village forgot the sound of the river.",
            "No inverno, a aldeia esquecia o som do rio.",
            "En invierno, el pueblo olvidaba el sonido del río.",
        ),
        (
            "Children skated where boats had floated in July.",
            "As crianças patinavam onde os barcos tinham flutuado em julho.",
            "Los niños patinaban donde los barcos habían flotado en julio.",
        ),
        (
            "Only the miller kept watching the ice, waiting for it to crack.",
            "Só o moleiro continuava a vigiar o gelo, esperando que rachasse.",
            "Solo el molinero seguía vigilando el hielo, esperando que se rompiera.",
        ),
    ],
    [
        (
            "My father repaired clocks that nobody came back to collect.",
            "Meu pai consertava relógios que ninguém voltava para buscar.",
            "Mi padre arreglaba relojes que nadie volvía a recoger.",
        ),
        (
            "The shelves filled with ticking strangers.",
            "As prateleiras se encheram de estranhos que faziam tique-taque.",
            "Los estantes se llenaron de extraños que hacían tictac.",
        ),
        (
            "When he died, they all stopped at the same minute.",
            "Quando ele morreu, todos pararam no mesmo minuto.",
            "Cuando murió, todos se detuvieron en el mismo minuto.",
        ),
    ],
]

LANGUAGES = {"pt": 1, "es": 2}


@dataclass(frozen=True)
class Scored:
    similarity: float
    edited: bool


def units(sentences: Sequence[str]) -> list[str]:
    return [*sentences, *(f"{a} {b}" for a, b in itertools.pairwise(sentences))]


def best(text: str, others: Sequence[str], vectors: dict[str, Vector]) -> float:
    return max(cosine(vectors[text], vectors[other]) for other in units(others))


def cases() -> list[tuple[list[str], list[str], str | None, str | None]]:
    """``(source sentences, translation sentences, omitted source, added translation)``."""
    out: list[tuple[list[str], list[str], str | None, str | None]] = []
    for language in LANGUAGES.values():
        for index, paragraph in enumerate(CORPUS):
            source = [row[0] for row in paragraph]
            target = [row[language] for row in paragraph]
            out.append((source, target, None, None))
            drop = index % len(paragraph)
            out.append((source, target[:drop] + target[drop + 1 :], source[drop], None))
            intruder = CORPUS[(index + 1) % len(CORPUS)][1][language]
            out.append((source, [*target[:1], intruder, *target[1:]], None, intruder))
    return out


def auc(scores: Sequence[Scored]) -> float:
    positives = [s.similarity for s in scores if s.edited]
    negatives = [s.similarity for s in scores if not s.edited]
    wins = sum((p < n) + 0.5 * (p == n) for p in positives for n in negatives)
    return wins / (len(positives) * len(negatives))


def quantile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


async def evaluate(embedder: Embedder) -> None:
    all_cases = cases()
    texts = list(
        dict.fromkeys(
            text for source, target, _, _ in all_cases for text in (*units(source), *units(target))
        )
    )
    # Load the model first (download, Ollama loading it into memory): the throughput is the
    # steady state a book sees.
    start = time.perf_counter()
    await embedder.embed(["warm up"])
    startup = time.perf_counter() - start
    start = time.perf_counter()
    vectors = dict(zip(texts, await embedder.embed(texts), strict=True))
    elapsed = time.perf_counter() - start
    scored: list[Scored] = []
    for source, target, omitted, added in all_cases:
        scored.extend(Scored(best(s, target, vectors), s == omitted) for s in source)
        scored.extend(Scored(best(t, source, vectors), t == added) for t in target)
    faithful = [s.similarity for s in scored if not s.edited]
    edited = [s.similarity for s in scored if s.edited]
    floor = round((statistics.median(edited) + quantile(faithful, 0.05)) / 2, 2)
    print(f"\n{embedder.model_id}")
    print(f"  AUC: {auc(scored):.3f}  ({len(edited)} edited, {len(faithful)} faithful sentences)")
    print(
        f"  faithful: p5 {quantile(faithful, 0.05):.3f}, median {statistics.median(faithful):.3f}"
    )
    print(f"  edited:   median {statistics.median(edited):.3f}, p95 {quantile(edited, 0.95):.3f}")
    print(f"  suggested bounds: floor {floor}, ceiling {round(quantile(faithful, 0.05), 2)}")
    print(f"  throughput: {len(texts) / elapsed:.1f} texts/s ({len(texts)} texts, {elapsed:.1f} s)")
    print(f"  start-up: {startup:.1f} s")


async def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description="E17-0 embedding model spike.")
    parser.add_argument("--ollama", action="append", default=[], help="an Ollama model")
    parser.add_argument("--onnx", action="append", default=[], help="a registry ONNX model")
    args = parser.parse_args(argv)
    embedders: list[Embedder] = [OllamaEmbedder(name) for name in args.ollama]
    embedders += [OnnxEmbedder(name) for name in args.onnx]
    if not embedders:
        parser.error("name at least one model (--ollama or --onnx)")
    failed = 0
    for embedder in embedders:
        try:
            await evaluate(embedder)
        except EmbeddingError as exc:
            print(f"\n{embedder.model_id}: {exc}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
