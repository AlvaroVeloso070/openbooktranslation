#set document(title: "Três Fábulas", author: ("Esopo", ))
#set page(width: 6in, height: 9in, margin: (inside: 20mm, outside: 16mm, top: 18mm, bottom: 22mm), numbering: none)
#set text(lang: "pt", region: "BR", font: ("Libertinus Serif", "New Computer Modern"), fallback: true, size: 10.5pt, hyphenate: auto)
#set par(justify: true, first-line-indent: 1.2em, leading: 0.65em, spacing: 0.65em)
#set heading(numbering: none)
#set figure(numbering: none)
#show heading: set block(above: 1.6em, below: 1em)
#show heading.where(level: 1): it => {
  pagebreak(weak: true)
  v(10%)
  align(center, text(size: 1.3em, it))
  v(1.5em)
}
#show heading.where(level: 2): it => align(center, it)
#show figure: set block(above: 1.2em, below: 1.2em)

#page(numbering: none)[#align(center + horizon)[#text(size: 2em, weight: "bold")[#"Três Fábulas"]

#v(2em)
#text(size: 1.2em)[#"Esopo"]]]

#outline(depth: 2)

#set page(numbering: "1")
#counter(page).update(1)

#heading(level: 1)[#"The "#emph[#"Inline"]#" Chapter"]

#"He said "#emph[#"never "#strong[#"ever"]]#" to "#super[#"1"]#" anyone."

#"First line"#linebreak()#"second line with an image "#box(image("assets/img-0001.svg", height: 1.2em, alt: "dot"))#" inside."

#"Run "#raw("make all")#" to build; "#"Lorem Ipsum"#" stays."

#raw("preformatted text\n  is skipped", block: true)

#"Text directly in a div."

#"Intro text before a list."

#list([#"First item"], [#"Second "#link("https://example.com/")[#"link"]#" item"])

#"Closing text after the list."

#quote(block: true)[#"A quoted paragraph."]

#"A small table"

#table(columns: 2, [#strong[#"Name"]], [#strong[#"Value"]], [#"Alpha"], [#"1"])

#"Gallia est omnis divisa in partes tres."

#"Page break here"#" and literal ⟦brackets⟧ too."

#figure(image("assets/img-0001.svg", width: 6pt, alt: "A dot"), caption: [#"Figure 1: a dot."])

#terms(terms.item([#"Term"], [#"Definition of the term."]))

#"An aside paragraph."

#"is a variable."

#pagebreak(weak: true)

#heading(level: 1)[#"Notes"]

#text(size: 0.85em)[#"1."#" The note says "#emph[#"hello"]#"."]
