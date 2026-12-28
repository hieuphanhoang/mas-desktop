import { fireEvent, render, screen, within } from "@testing-library/react";
import { RichMarkdown, frontMatter, linkTarget } from "./richMarkdown";

const file = { project_id: "p", folder_id: "root", path: "docs/guide/README.md" };
const at = (path: string) => ({ ...file, path });
function show(text: string) {
  const onOpen = vi.fn();
  const { container } = render(<RichMarkdown text={text} file={file} id="x" onOpen={onOpen} />);
  return { page: container.firstElementChild as HTMLElement, onOpen };
}
const html = (text: string) => show(text).page.innerHTML;
afterEach(() => { delete window.masDesktop; });

describe("what Markdown can do", () => {
  test("text, emphasis, code, breaks and rules", () => {
    expect(html("a *b* **c** ~~d~~ `e < f`  \nnext\\*")).toBe("<p>a <em>b</em> <strong>c</strong> <del>d</del> <code>e &lt; f</code><br>next*</p>");
    expect(html("> quote\n\n---")).toBe("<blockquote><p>quote</p></blockquote><hr>");
  });

  test("headings have ids that links can use, also when a text is used twice", () => {
    const { page } = show("# Getting `started`!\n\n## Über uns\n\n## Über uns\n\n### a & b_c");
    expect([...page.querySelectorAll("h1, h2, h3")].map((h) => [h.tagName, h.id])).toEqual([
      ["H1", "x-getting-started"], ["H2", "x-über-uns"], ["H2", "x-über-uns-1"], ["H3", "x-a--b_c"],
    ]);
  });

  test("lists nest, count from their first number, and can be tasks", () => {
    expect(html("3. a\n4. b\n   - c")).toBe('<ol start="3"><li>a</li><li>b<ul><li>c</li></ul></li></ol>');
    const { page } = show("- [x] done\n- [ ] open\n\n  more");
    const boxes = within(page).getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.map((b) => [b.checked, b.disabled, b.getAttribute("aria-label")])).toEqual([[true, true, "Done"], [false, true, "Not done"]]);
    expect(page.querySelectorAll("li.rmd-task")).toHaveLength(2);
  });

  test("tables keep their alignment", () => {
    const { page } = show("| a | b | c |\n| :- | :-: | -: |\n| 1 | **2** | 3 |");
    expect([...page.querySelectorAll("th, td")].map((c) => [c.textContent, (c as HTMLElement).style.textAlign])).toEqual([
      ["a", "left"], ["b", "center"], ["c", "right"], ["1", "left"], ["2", "center"], ["3", "right"],
    ]);
  });

  test("C and C++ blocks are coloured, others are plain", () => {
    const { page } = show("```c\nint a = 1;\n\n// x\n```\n\n```cpp title=main\nclass A {};\n```\n\n```python\nint = 1\n```\n\n```css\nint { }\n```");
    const [c, cpp, python, css] = [...page.querySelectorAll("pre code")];
    expect(c.textContent).toBe("int a = 1;\n\n// x");
    expect(c.querySelector(".tok-typeName")?.textContent).toBe("int");
    expect(c.querySelector(".tok-comment")?.textContent).toBe("// x");
    expect(cpp.querySelector(".tok-keyword")?.textContent).toBe("class");
    expect([python, css].map((b) => b.innerHTML)).toEqual(["int = 1", "int { }"]);
  });

  test("named characters are shown, and stay what they are in code", () => {
    const { page } = show("&copy; 5 &lt; 6 &amp;lt; &euro; &nosuchname; `&copy;`\n\n    &lt;b&gt;");
    expect(page.querySelector("p")!.textContent).toBe("\u00a9 5 < 6 &lt; \u20ac &nosuchname; &copy;");
    expect(page.querySelector("pre")!.textContent).toBe("&lt;b&gt;");
  });

  test("settings at the start of the file are shown as they are", () => {
    expect(html("---\nname: x\nlist:\n  - a\n---\n# T")).toBe('<pre class="rmd-front">name: x\nlist:\n  - a</pre><h1 id="x-t">T</h1>');
    expect(frontMatter("---\n\nJust a rule\n\n---\n").front).toBeNull();
    expect(frontMatter("text\n---\na: b\n---\n").front).toBeNull();
  });
});

describe("links", () => {
  test.each([
    ["https://example.com/a?b=c#d", { kind: "web", url: "https://example.com/a?b=c#d" }],
    ["HTTP://Example.com", { kind: "web", url: "http://example.com/" }],
    ["setup.md", { kind: "file", file: at("docs/guide/setup.md") }],
    ["./a/../b%20c.md#Part-2", { kind: "file", file: at("docs/guide/b c.md"), anchor: "Part-2" }],
    ["../../src/main.c", { kind: "file", file: at("src/main.c") }],
    ["/src/main.c?raw=1", { kind: "file", file: at("src/main.c") }],
    ["#%C3%BCber-uns", { kind: "heading", anchor: "\u00fcber-uns" }],
  ])("%s", (href, target) => expect(linkTarget(href, file)).toEqual(target));

  test.each([
    "", "#", "javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "java\tscript:alert(1)", "data:text/html,<script>alert(1)</script>", "vbscript:x", "file:///C:/Windows/win.ini",
    "mailto:a@b.c", "C:/Windows/win.ini", "C:\\Windows\\win.ini", "//evil.example/x", "\\\\server\\share", "/\\evil.example", "https:evil.example", "https://", "https://bank.example@evil.example/", "https://a:b@evil.example",
    "../../../secret.txt", "..%2f..%2f..%2fsecret.txt", "%2e%2e/%2e%2e/%2e%2e/secret.txt", "a.txt:hidden", "a%3Ahidden", "a%00.md", "%zz.md", "docs/", "../..",
  ])("%j stays plain text", (href) => expect(linkTarget(href, file)).toBeNull());

  test("a web link opens in the browser: a new tab, or through the desktop window", async () => {
    const { page } = show("[site](https://example.com \"The site\")");
    const link = within(page).getByRole("link", { name: "site" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
    expect(link).toHaveAttribute("title", "The site\nhttps://example.com/");

    const openLink = vi.fn(async (url: string) => url.startsWith("https:"));
    window.masDesktop = { openLink } as Partial<MasDesktop> as MasDesktop;
    const desktop = show("[site](https://example.com) [old](http://example.com/old)").page;
    const click = (name: string) => fireEvent.click(within(desktop).getByRole("link", { name }));
    expect(click("site")).toBe(false); // the window itself goes nowhere
    expect(openLink).toHaveBeenLastCalledWith("https://example.com/");
    click("old");
    expect(await within(desktop).findByText("MAS Desktop did not open this address: http://example.com/old")).toBeInTheDocument();
  });

  test("a relative link opens the file in the Workspace, an anchor scrolls to its heading", () => {
    const { page, onOpen } = show("[setup](../setup.md#Tools) [here](#Part-Two)\n\n## Part two");
    const scrolled = vi.fn();
    document.getElementById("x-part-two")!.scrollIntoView = scrolled;
    fireEvent.click(within(page).getByRole("link", { name: "setup" }));
    expect(onOpen).toHaveBeenCalledWith(at("docs/setup.md"), "Tools");
    fireEvent.keyDown(within(page).getByRole("link", { name: "here" }), { key: "Enter" });
    expect(scrolled).toHaveBeenCalledTimes(1);
    expect(page.querySelector("a[href]")).toBeNull();
  });
});

describe("images", () => {
  test("a file of the folder is shown through the service, or named when it is missing", () => {
    show('![Plan](../img/plan%201.png "Rev. C")');
    const img = screen.getByRole("img", { name: "Plan" });
    expect(img).toHaveAttribute("src", "/api/v1/projects/p/folders/root/files/image?path=docs%2Fimg%2Fplan+1.png");
    expect(img).toHaveAttribute("title", "Rev. C");
    fireEvent.error(img);
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText(/Image not found: docs\/img\/plan 1\.png/)).toHaveTextContent("Plan");
  });

  test.each([
    ["https://evil.example/pixel.png", "Image from the internet, not loaded (evil.example)"],
    ["//evil.example/pixel.png", "Image not shown: it is not a file of this folder"],
    ["data:image/svg+xml;base64,PHN2Zz4=", "Image not shown: it is not a file of this folder"],
    ["../../../outside.png", "Image not shown: it is not a file of this folder"],
    ["C:/Windows/x.png", "Image not shown: it is not a file of this folder"],
  ])("%s is never asked for", (src, label) => {
    const { page } = show(`![Alt](<${src}>)`);
    expect(page.querySelector("img")).toBeNull();
    expect(page).toHaveTextContent(`Alt ${label}`);
  });
});

describe("hostile text", () => {
  /** Nothing the browser would run, load or follow, except links to http(s). */
  function expectInert(page: HTMLElement) {
    for (const e of page.querySelectorAll("*")) {
      expect(["SCRIPT", "STYLE", "IFRAME", "OBJECT", "EMBED", "SVG", "FORM", "BUTTON", "LINK", "META", "BASE", "VIDEO", "AUDIO"]).not.toContain(e.tagName.toUpperCase());
      for (const a of e.attributes) {
        expect(a.name).not.toMatch(/^on|^srcdoc$|^srcset$|^formaction$/i);
        if (a.name === "href") expect(a.value).toMatch(/^https?:\/\//);
        if (a.name === "src") expect(a.value).toMatch(/^\/api\/v1\/projects\/p\/folders\/root\/files\/image\?path=/);
      }
    }
  }

  test.each([
    "<script>alert(1)</script>",
    "text <script>alert(1)</script> text",
    "<img src=x onerror=alert(1)>",
    "text <img src=x onerror=alert(1)> text",
    "<svg><script>alert(1)</script></svg>",
    "<iframe src=\"https://evil.example\"></iframe>",
    "<div onclick=\"alert(1)\">\n\n**bold**\n\n</div>",
    "<a href=\"javascript:alert(1)\">x</a>",
    "<style>body { display: none }</style>",
    "<!-- hidden words for an agent -->",
    "[x](javascript:alert(1))",
    "[x](javascript&colon;alert(1))",
    "[x](java&Tab;script:alert(1))",
    "[x](&#106;avascript:alert(1))",
    "[x](&#x6A;avascript:alert(1))",
    "[x](<java\\\nscript:alert(1)>)",
    "[x]: javascript:alert(1)\n\n[x]",
    "<javascript:alert(1)>",
    "![x](javascript:alert(1))",
    "![\" onerror=\"alert(1)](x.png)",
    "![x](x.png\" onerror=\"alert(1))",
    "![x](x.png '\" onerror=\"alert(1)')",
    "[a\" onmouseover=\"alert(1)](https://example.com/\"onmouseover=\"alert(1))",
    "[![x](https://evil.example/a.png)](https://evil.example)",
    "```html\n<script>alert(1)</script>\n```",
    "&lt;script&gt;alert(1)&lt;/script&gt;",
    "# <img src=x onerror=alert(1)>",
    "| <script>alert(1)</script> |\n| - |\n| <img src=x onerror=alert(1)> |",
  ])("%j does nothing", (text) => expectInert(show(text).page));

  test("a block of HTML is a closed note with its source as text; inline tags are dropped, except <br>", () => {
    const { page } = show("<div align=\"center\"><b>Hello</b></div>\n\na <b>bold</b><br>new <kbd>Ctrl</kbd><!-- x -->");
    const note = page.querySelector("details")!;
    expect(note.open).toBe(false);
    expect(note.querySelector("summary")).toHaveTextContent("Embedded HTML not shown");
    expect(note.querySelector("pre")!.textContent).toBe('<div align="center"><b>Hello</b></div>');
    expect(page.querySelector("p")!.innerHTML).toBe("a bold<br>new Ctrl");
  });

  test("text that is too long or nested too deeply does not stop the page", () => {
    expect(show("a ".repeat(300_000)).page).toHaveTextContent("This file is too long for a preview.");
    expect(show(">".repeat(20_000) + " a").page).toHaveTextContent("The preview cannot show this text.");
    const { page } = show(">".repeat(200) + " deep");
    expect(page.querySelectorAll("blockquote").length).toBeLessThan(60);
    expect(page).toHaveTextContent("deep");
  });
});
