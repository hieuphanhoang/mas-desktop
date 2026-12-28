// The page must pass the engine's content policy: scripts and fonts only as files of the app itself.
import html from "../../index.html?raw";
import fonts from "../styles/fonts.css?raw";

test("the page has no inline script and asks no other address", () => {
  const page = new DOMParser().parseFromString(html, "text/html");
  const scripts = [...page.querySelectorAll("script")];
  expect(scripts.map((s) => s.getAttribute("src"))).toEqual(["/theme.js", "/src/main.tsx"]);
  expect(scripts.map((s) => s.textContent)).toEqual(["", ""]);
  expect(html).not.toMatch(/https?:|data:/);
});

test("every font is a file of an installed package", () => {
  const sources = [...fonts.matchAll(/src: ([^;]+);/g)].map((m) => m[1]);
  expect(sources).toHaveLength(21);
  for (const s of sources) expect(s).toMatch(/^url\("@fontsource\/[\w-]+\/files\/[\w-]+\.woff2"\) format\("woff2"\)$/);
});
