# ruff: noqa: E501  (prose, SVG and OPF templates read better unwrapped)
"""Build the prototype's sample books: an English original and its Brazilian Portuguese translation.

The fables are short retellings written for this prototype (Aesop's fables are public domain).
Both EPUBs get a synthetic page list, as the E11 e-reader export adds one, so the reader can show
"page X of Y". The script also writes the same text as translation blocks
(`src/mocks/fables-blocks.json`), in the shape the server's block listing uses, for the Review
screen.

Usage: python3 scripts/make_sample_epub.py public/sample
"""

from __future__ import annotations

import json
import sys
import zipfile
from html import escape
from pathlib import Path

CHARS_PER_PAGE = 300

EN = {
    "lang": "en",
    "title": "Fables Retold",
    "subtitle": "Eight short fables after Aesop",
    "toc": "Contents",
    "moral": "Moral",
    "fables": [
        (
            "The Fox and the Grapes",
            [
                "Late in the summer, when the fields had gone brown and the streams ran thin, a fox "
                "came upon a vineyard at the edge of a farm. Above the old stone wall hung heavy "
                "bunches of grapes, dark and dusty, so ripe that the wasps had already found them.",
                "The fox had not eaten since the morning. She crouched, sprang, and snapped at the "
                "air a hand's breadth below the lowest bunch. She tried again from a running start, "
                "and again from the top of a fallen log, and each time she landed in the dry grass "
                "with nothing in her mouth but dust.",
                "At last she sat down, smoothed her fur, and looked up at the vine with great "
                "dignity. “They are sour,” she announced to no one in particular. "
                "“Anyone can see they are sour. I would not eat them if they were handed to "
                "me on a plate.” And she trotted off, very pleased with how little she wanted "
                "them.",
            ],
            "It is easy to despise what you cannot have.",
        ),
        (
            "The Tortoise and the Hare",
            [
                "A hare who was proud of his long legs liked to tease the tortoise about her short "
                "ones. “Do you ever arrive anywhere,” he asked, “or do you simply "
                "die on the way?” The tortoise, who was tired of hearing it, challenged him "
                "to a race.",
                "The animals marked a course from the oak tree to the mill pond. The hare shot "
                "off at the signal and was out of sight before the tortoise had taken ten steps. "
                "Halfway along the course he looked back, saw nothing but an empty road, and "
                "decided there was time for a short rest in the shade of a hedge.",
                "The afternoon was warm and the grass was soft. The short rest became a long "
                "sleep. Meanwhile the tortoise walked on, one plain step after another, past the "
                "hedge, past the sleeping hare, and down the slope toward the pond.",
                "When the hare woke, the sun was low. He ran as he had never run before, but the "
                "animals were already cheering, and the tortoise was resting at the finish line "
                "with her eyes half closed.",
            ],
            "Slow and steady wins the race.",
        ),
        (
            "The Ant and the Grasshopper",
            [
                "All summer long the grasshopper sang in the meadow. He sang at dawn, he sang at "
                "noon, and he sang at dusk, when the light turned gold and the crickets joined in. "
                "Every so often an ant would pass beneath him, carrying a grain of wheat twice "
                "her size toward the nest.",
                "“Why work so hard on such a beautiful day?” the grasshopper called "
                "down. “Come and sing with me.” The ant answered that she was storing "
                "food for the winter and that he might think of doing the same. The grasshopper "
                "laughed. Winter was a rumour; the meadow was full of food.",
                "Then the frost came. The meadow went silent, and the grasshopper, thin and cold, "
                "knocked at the door of the ants' nest to ask for a little of their grain. The "
                "ant looked at him for a long moment. “You sang all summer,” she said, "
                "“so dance all winter.”",
            ],
            "Prepare today for the needs of tomorrow.",
        ),
        (
            "The Boy Who Cried Wolf",
            [
                "A shepherd boy watched the village flock on a hillside above the houses. The "
                "days were long and nothing ever happened, so one afternoon, to see what would "
                "happen, he ran down the path shouting, “Wolf! Wolf! The wolf is at the "
                "sheep!”",
                "The villagers dropped their tools and came running with sticks and pitchforks. "
                "There was no wolf. The boy laughed until he had to sit down. A week later he did "
                "it again, and again they came, and again he laughed, and this time they walked "
                "home without a word.",
                "Not long after, a wolf really did come out of the forest. The boy ran down the "
                "hill crying out as loudly as he could. The villagers heard him, looked at one "
                "another, and went on with their work. Nobody came, and the wolf ate as many "
                "sheep as it pleased.",
            ],
            "A liar is not believed even when he tells the truth.",
        ),
        (
            "The Lion and the Mouse",
            [
                "A lion was asleep in the sun when a mouse, running blindly through the grass, "
                "ran straight across his nose. The lion woke and pinned the mouse under one great "
                "paw. “Please let me go,” said the mouse. “One day I may be able "
                "to repay you.”",
                "The idea that a mouse could ever help a lion amused him so much that he lifted "
                "his paw and let her run. Some days later the lion was caught in a hunter's net. "
                "The more he struggled, the tighter the ropes drew, and his roars of rage rolled "
                "across the whole plain.",
                "The mouse heard him and recognised the voice. She ran to the net, found the main "
                "rope, and gnawed at it until it parted. One strand gave, then another, and soon "
                "the lion was able to shake himself free.",
            ],
            "Little friends may prove great friends.",
        ),
        (
            "The Crow and the Pitcher",
            [
                "In a dry season a crow, half dead with thirst, found a pitcher standing in a "
                "garden. There was water in it, but only a little at the bottom, and however far "
                "she pushed her head into the narrow neck, her beak could not reach it.",
                "She tried to tip the pitcher over, but it was too heavy. She was about to give "
                "up when she noticed the pebbles scattered on the garden path. One by one she "
                "picked them up and dropped them into the pitcher.",
                "With every pebble the water rose a little. It was slow work, and the sun was "
                "hot, but at last the water came up close enough to the brim for her to drink "
                "her fill.",
            ],
            "Little by little does the trick.",
        ),
        (
            "The North Wind and the Sun",
            [
                "The North Wind and the Sun were arguing about which of them was the stronger. "
                "Below them, a traveller was walking along the road in a heavy cloak. They "
                "agreed that whoever could make him take it off would be the winner.",
                "The North Wind went first. He blew a cold, hard gale that bent the trees and "
                "tore at the traveller's clothes, but the harder he blew, the more tightly the "
                "man wrapped the cloak around himself. At last the Wind gave up.",
                "Then the Sun came out from behind a cloud and shone gently on the road. The "
                "traveller loosened his cloak. The Sun shone a little warmer, and the man, wiping "
                "his forehead, took off the cloak altogether and sat down in the shade of a tree.",
            ],
            "Gentleness often succeeds where force fails.",
        ),
        (
            "The Town Mouse and the Country Mouse",
            [
                "A country mouse invited her cousin from the town to visit. She served what she "
                "had: barley, roots, a few dried peas. The town mouse nibbled politely and then "
                "said, “How can you live like this? Come back with me and see how a mouse "
                "ought to live.”",
                "In the town house they found the remains of a feast on the dining-room table: "
                "cake, cheese, figs and honey. They had barely begun to eat when the door flew "
                "open and two great dogs bounded in, barking. The mice fled into a crack in the "
                "wall and waited there, trembling, until the house was quiet again.",
                "The country mouse gathered her things. “Thank you for the dinner,” she "
                "said. “I would rather have barley in peace than cake in fear.”",
            ],
            "Better a little in safety than plenty with worry.",
        ),
    ],
}

PT = {
    "lang": "pt-BR",
    "title": "Fábulas recontadas",
    "subtitle": "Oito fábulas curtas a partir de Esopo",
    "toc": "Sumário",
    "moral": "Moral",
    "fables": [
        (
            "A raposa e as uvas",
            [
                "No fim do verão, quando os campos já estavam secos e os riachos "
                "corriam rasos, uma raposa chegou a uma parreira na beira de uma fazenda. Por "
                "cima do velho muro de pedra pendiam cachos pesados de uva, escuros e "
                "empoeirados, tão maduros que as vespas já os tinham encontrado.",
                "A raposa não comia desde a manhã. Agachou-se, saltou e abocanhou o ar "
                "um palmo abaixo do cacho mais baixo. Tentou de novo pegando impulso, e de novo "
                "do alto de um tronco caído, e a cada vez caía na grama seca sem nada "
                "na boca além de poeira.",
                "Por fim sentou-se, alisou o pelo e olhou para a parreira com muita dignidade. "
                "— Estão verdes — anunciou para ninguém em particular. "
                "— Qualquer um vê que estão verdes. Eu não as comeria nem se "
                "me servissem num prato. E foi embora trotando, muito satisfeita com o pouco que "
                "as queria.",
            ],
            "É fácil desprezar o que não se pode ter.",
        ),
        (
            "A tartaruga e a lebre",
            [
                "Uma lebre que se orgulhava das pernas compridas gostava de caçoar das "
                "pernas curtas da tartaruga. — Você chega a algum lugar — "
                "perguntava — ou morre no caminho? A tartaruga, cansada de ouvir isso, "
                "desafiou-a para uma corrida.",
                "Os bichos marcaram um percurso do carvalho até o açude do moinho. A "
                "lebre disparou ao sinal e sumiu de vista antes que a tartaruga desse dez passos. "
                "Na metade do caminho olhou para trás, viu apenas a estrada vazia e decidiu "
                "que havia tempo para um descanso curto à sombra de uma sebe.",
                "A tarde estava quente e a grama, macia. O descanso curto virou um sono longo. "
                "Enquanto isso a tartaruga seguia, um passo simples depois do outro, passou pela "
                "sebe, passou pela lebre adormecida e desceu a encosta rumo ao açude.",
                "Quando a lebre acordou, o sol já estava baixo. Correu como nunca tinha "
                "corrido, mas os bichos já comemoravam, e a tartaruga descansava na linha de "
                "chegada com os olhos semicerrados.",
            ],
            "Devagar e sempre se vai ao longe.",
        ),
        (
            "A formiga e a cigarra",
            [
                "O verão inteiro a cigarra cantou no prado. Cantava ao amanhecer, cantava ao "
                "meio-dia e cantava ao entardecer, quando a luz ficava dourada e os grilos se "
                "juntavam a ela. De vez em quando passava por baixo uma formiga, carregando para "
                "o formigueiro um grão de trigo duas vezes maior do que ela.",
                "— Por que trabalhar tanto num dia tão bonito? — chamava a "
                "cigarra. — Venha cantar comigo. A formiga respondia que estava guardando "
                "comida para o inverno e que ela faria bem em fazer o mesmo. A cigarra ria. O "
                "inverno era um boato; o prado estava cheio de comida.",
                "Então veio a geada. O prado silenciou, e a cigarra, magra e com frio, "
                "bateu à porta do formigueiro para pedir um pouco de grão. A formiga "
                "olhou para ela por um bom tempo. — Você cantou o verão todo "
                "— disse. — Agora dance o inverno inteiro.",
            ],
            "Prepare-se hoje para as necessidades de amanhã.",
        ),
        (
            "O menino que gritava lobo",
            [
                "Um pastorzinho vigiava o rebanho da aldeia numa encosta acima das casas. Os "
                "dias eram longos e nunca acontecia nada, então certa tarde, só para "
                "ver no que dava, desceu a trilha gritando: — Lobo! Lobo! O lobo está "
                "atacando as ovelhas!",
                "Os aldeões largaram as ferramentas e vieram correndo com paus e forcados. "
                "Não havia lobo nenhum. O menino riu até ter de se sentar. Uma semana "
                "depois fez de novo, e de novo eles vieram, e de novo ele riu, e dessa vez "
                "voltaram para casa sem dizer uma palavra.",
                "Pouco tempo depois um lobo saiu de verdade da floresta. O menino desceu o morro "
                "gritando o mais alto que podia. Os aldeões o ouviram, entreolharam-se e "
                "continuaram o trabalho. Ninguém apareceu, e o lobo comeu quantas ovelhas "
                "quis.",
            ],
            "Ninguém acredita no mentiroso, nem quando ele diz a verdade.",
        ),
        (
            "O leão e o rato",
            [
                "Um leão dormia ao sol quando um rato, correndo às cegas pelo capim, "
                "passou bem por cima do seu focinho. O leão acordou e prendeu o rato sob "
                "uma pata enorme. — Por favor, me solte — disse o rato. — Um dia "
                "talvez eu possa retribuir.",
                "A ideia de que um rato pudesse ajudar um leão o divertiu tanto que ele "
                "levantou a pata e o deixou fugir. Dias depois o leão caiu na rede de um "
                "caçador. Quanto mais se debatia, mais as cordas apertavam, e seus rugidos "
                "de fúria rolavam por toda a planície.",
                "O rato ouviu e reconheceu a voz. Correu até a rede, achou a corda "
                "principal e roeu até parti-la. Um fio cedeu, depois outro, e logo o "
                "leão conseguiu se sacudir e ficar livre.",
            ],
            "Amigos pequenos podem ser grandes amigos.",
        ),
        (
            "A gralha e o jarro",
            [
                "Numa época de seca, uma gralha quase morta de sede encontrou um jarro num "
                "jardim. Havia água dentro, mas só um pouco no fundo, e por mais que "
                "enfiasse a cabeça no gargalo estreito, o bico não alcançava.",
                "Tentou virar o jarro, mas era pesado demais. Estava para desistir quando "
                "reparou nas pedrinhas espalhadas pelo caminho do jardim. Uma a uma, foi "
                "pegando-as e jogando-as dentro do jarro.",
                "A cada pedrinha a água subia um pouco. Era um trabalho lento, e o sol "
                "estava forte, mas por fim a água chegou perto o bastante da borda para "
                "ela beber até se fartar.",
            ],
            "De grão em grão a galinha enche o papo.",
        ),
        (
            "O vento norte e o sol",
            [
                "O Vento Norte e o Sol discutiam qual dos dois era o mais forte. Lá "
                "embaixo, um viajante seguia pela estrada enrolado numa capa pesada. "
                "Combinaram que venceria quem conseguisse fazê-lo tirar a capa.",
                "O Vento Norte foi primeiro. Soprou uma ventania fria e dura que vergava as "
                "árvores e puxava as roupas do viajante, mas quanto mais forte soprava, "
                "mais o homem se enrolava na capa. Por fim o Vento desistiu.",
                "Então o Sol saiu de trás de uma nuvem e brilhou suavemente sobre a "
                "estrada. O viajante afrouxou a capa. O Sol esquentou um pouco mais, e o homem, "
                "enxugando a testa, tirou a capa de vez e sentou-se à sombra de uma "
                "árvore.",
            ],
            "A brandura muitas vezes vence onde a força falha.",
        ),
        (
            "O rato da cidade e o rato do campo",
            [
                "Uma ratinha do campo convidou a prima da cidade para uma visita. Serviu o que "
                "tinha: cevada, raízes, algumas ervilhas secas. A rata da cidade beliscou "
                "por educação e depois disse: — Como você consegue viver "
                "assim? Venha comigo e veja como uma rata deve viver.",
                "Na casa da cidade encontraram os restos de um banquete na mesa da sala de "
                "jantar: bolo, queijo, figos e mel. Mal tinham começado a comer quando a "
                "porta se escancarou e dois cães enormes entraram latindo. As ratas fugiram "
                "para uma fresta na parede e ficaram ali, tremendo, até a casa silenciar "
                "de novo.",
                "A ratinha do campo juntou suas coisas. — Obrigada pelo jantar — "
                "disse. — Prefiro cevada em paz a bolo com medo.",
            ],
            "Mais vale pouco com sossego do que muito com aflição.",
        ),
    ],
}

ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]

CSS = """
body { font-family: serif; line-height: 1.55; margin: 0 4%; }
h1 { font-size: 1.9em; text-align: center; margin: 22% 0 0.3em; font-weight: normal; }
h2 { font-size: 1.35em; font-weight: normal; margin: 2.2em 0 1.2em; }
h2 .num { display: block; font-size: 0.7em; letter-spacing: 0.08em; opacity: 0.6; }
p { margin: 0; text-indent: 1.4em; text-align: justify; hyphens: auto; }
h2 + p { text-indent: 0; }
p.moral { margin-top: 1.4em; text-indent: 0; font-style: italic; }
p.subtitle { text-align: center; text-indent: 0; font-style: italic; opacity: 0.75; }
"""

COVER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 900" width="600" height="900">
<rect width="600" height="900" fill="#4f6461"/>
<rect x="36" y="36" width="528" height="828" fill="none" stroke="#e9e2d3" stroke-opacity=".55" stroke-width="2"/>
<circle cx="300" cy="380" r="120" fill="none" stroke="#e9e2d3" stroke-opacity=".45" stroke-width="2"/>
<circle cx="300" cy="380" r="76" fill="#e9e2d3" fill-opacity=".12"/>
<text x="300" y="610" text-anchor="middle" font-family="Georgia, serif" font-size="58" fill="#efe8dc">{title}</text>
<text x="300" y="664" text-anchor="middle" font-family="Georgia, serif" font-style="italic" font-size="24" fill="#efe8dc" fill-opacity=".75">{subtitle}</text>
<text x="300" y="800" text-anchor="middle" font-family="Georgia, serif" font-size="22" letter-spacing="4" fill="#efe8dc" fill-opacity=".7">AESOP</text>
</svg>
"""


def xhtml(lang: str, title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'lang="{lang}" xml:lang="{lang}">\n<head><title>{escape(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f"<body>\n{body}\n</body>\n</html>\n"
    )


def build(book: dict, out: Path) -> None:
    lang = book["lang"]
    pages: list[tuple[str, int]] = []  # (href#id, number)
    counter = {"chars": 0, "page": 0}

    def page_break(href: str) -> str:
        counter["page"] += 1
        n = counter["page"]
        pages.append((f"{href}#page{n}", n))
        return f'<span epub:type="pagebreak" role="doc-pagebreak" id="page{n}" title="{n}"/>'

    files: dict[str, str] = {}
    title_body = (
        page_break("title.xhtml")
        + f'<h1>{escape(book["title"])}</h1><p class="subtitle">{escape(book["subtitle"])}</p>'
    )
    files["title.xhtml"] = xhtml(lang, book["title"], title_body)

    chapters = []
    for i, (name, paras, moral) in enumerate(book["fables"]):
        href = f"fable{i + 1}.xhtml"
        chapters.append((href, f"{ROMAN[i]}. {name}"))
        counter["chars"] = 0
        parts = [page_break(href), f'<section epub:type="chapter" id="f{i + 1}">']
        parts.append(f'<h2><span class="num">{ROMAN[i]}</span>{escape(name)}</h2>')
        for para in paras:
            if counter["chars"] >= CHARS_PER_PAGE:
                parts.append(page_break(href))
                counter["chars"] = 0
            parts.append(f"<p>{escape(para)}</p>")
            counter["chars"] += len(para)
        parts.append(
            f'<p class="moral"><strong>{book["moral"]}:</strong> {escape(moral)}</p></section>'
        )
        files[href] = xhtml(lang, name, "\n".join(parts))

    toc_items = "\n".join(f'<li><a href="{h}">{escape(t)}</a></li>' for h, t in chapters)
    page_items = "\n".join(f'<li><a href="{h}">{n}</a></li>' for h, n in pages)
    nav_body = (
        f'<nav epub:type="toc" id="toc"><h2>{book["toc"]}</h2><ol>{toc_items}</ol></nav>\n'
        f'<nav epub:type="page-list" hidden=""><ol>{page_items}</ol></nav>'
    )
    files["nav.xhtml"] = xhtml(lang, book["toc"], nav_body)

    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    ]
    manifest.append('<item id="css" href="style.css" media-type="text/css"/>')
    manifest.append(
        '<item id="cover" href="cover.svg" media-type="image/svg+xml" properties="cover-image"/>'
    )
    spine = []
    for name in ["title.xhtml", *[h for h, _ in chapters]]:
        item_id = name.removesuffix(".xhtml")
        manifest.append(f'<item id="{item_id}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="{item_id}"/>')

    opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id" xml:lang="{lang}">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="id">urn:uuid:5b0c3c56-1f8e-4a52-9d55-0e3a1a0000{"01" if lang == "en" else "02"}</dc:identifier>
    <dc:title>{escape(book["title"])}</dc:title>
    <dc:creator>Aesop</dc:creator>
    <dc:language>{lang}</dc:language>
    <meta property="dcterms:modified">2026-12-01T00:00:00Z</meta>
    <meta name="cover" content="cover"/>
  </metadata>
  <manifest>
    {chr(10).join("    " + m for m in manifest).strip()}
  </manifest>
  <spine>
    {chr(10).join("    " + s for s in spine).strip()}
  </spine>
</package>
"""
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>\n'
    )
    cover = COVER.format(title=escape(book["title"]), subtitle=escape(book["subtitle"]))

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/style.css", CSS, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/cover.svg", cover, zipfile.ZIP_DEFLATED)
        for name, text in files.items():
            z.writestr(f"OEBPS/{name}", text, zipfile.ZIP_DEFLATED)
    if lang == "en":
        (out.parent / "cover.svg").write_text(cover, encoding="utf-8")
    print(f"{out}: {len(chapters)} chapters, {counter['page']} pages")


XHTML = "{http://www.w3.org/1999/xhtml}"


def blocks(original: dict, translation: dict, out: Path) -> None:
    """Pair the two books block by block, with placeholders as the server writes them."""
    strong = {"n": 1, "tag": f"{XHTML}strong", "attrs": {}, "void": False}
    chapters = []
    pairs = zip(original["fables"], translation["fables"], strict=True)
    for i, ((name, paras, moral), (t_name, t_paras, t_moral)) in enumerate(pairs):
        items = [{"kind": "heading", "source": name, "translation": t_name, "spans": []}]
        items += [
            {"kind": "paragraph", "source": a, "translation": b, "spans": []}
            for a, b in zip(paras, t_paras, strict=True)
        ]
        items.append(
            {
                "kind": "paragraph",
                "source": f"⟦1⟧{original['moral']}:⟦/1⟧ {moral}",
                "translation": f"⟦1⟧{translation['moral']}:⟦/1⟧ {t_moral}",
                "spans": [strong],
            }
        )
        chapters.append({"title": f"{ROMAN[i]}. {name}", "blocks": items})
    out.write_text(json.dumps({"chapters": chapters}, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{out}: {sum(len(c['blocks']) for c in chapters)} blocks")


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "public/sample")
    build(EN, target / "fables-en.epub")
    build(PT, target / "fables-pt-BR.epub")
    blocks(EN, PT, Path(__file__).parent.parent / "src" / "mocks" / "fables-blocks.json")


if __name__ == "__main__":
    main()
