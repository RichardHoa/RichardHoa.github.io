"use strict";

const Mindmap = (() => {
    const ALLOWED_TAGS = new Set([
        "p", "br", "b", "strong", "i", "em", "u", "s", "sub", "sup", "ul", "ol", "li",
        "a", "blockquote", "code", "pre", "table", "thead", "tbody", "tr", "th", "td",
    ]);
    // Dropped with everything inside them. Images point at files on Hoa's computer, not the site.
    const DROPPED_TAGS = new Set(["head", "script", "style", "title", "img", "iframe", "object", "embed", "svg"]);
    const SAFE_HREF = /^(https?:|mailto:)/i;

    function sanitize(source) {
        const fragment = document.createDocumentFragment();
        for (const child of source.childNodes) {
            if (child.nodeType === Node.TEXT_NODE) {
                fragment.append(child.textContent);
                continue;
            }
            if (child.nodeType !== Node.ELEMENT_NODE) continue;

            const tag = child.localName.toLowerCase();
            if (DROPPED_TAGS.has(tag)) continue;

            const inner = sanitize(child);
            const href = child.getAttribute("href");
            const keep = ALLOWED_TAGS.has(tag) && (tag !== "a" || (href && SAFE_HREF.test(href)));
            if (!keep) {
                fragment.append(inner);
                continue;
            }

            const element = document.createElement(tag);
            if (tag === "a") {
                element.setAttribute("href", href);
                element.setAttribute("rel", "noopener noreferrer");
                element.setAttribute("target", "_blank");
            }
            element.append(inner);
            fragment.append(element);
        }
        return fragment;
    }

    const VIETNAMESE_SYLLABLE = /^(ngh|ng|nh|kh|ch|ph|th|tr|gh|gi|qu|[bcdghklmnprstvx])?[aeiouy]{1,3}(ch|ng|nh|[cmnpt])?$/;
    const VIETNAMESE_MARKS = /[\u0300\u0301\u0302\u0303\u0306\u0309\u031b\u0323]/g;
    // English words that are also spelled like unaccented Vietnamese syllables.
    const ENGLISH_LOOKALIKES = new Set(
        ("a am an at be but by can do get go he him hit i in it let man me men met no not on put run set so ten "
            + "than that the them then thin thing to too up").split(" "),
    );

    // The notes switch language mid-sentence and Freeplane stores no language, so it has to be guessed. Unaccented
    // syllables ("Nam" in "Việt Nam") count only beside an accented one; alone they are indistinguishable from English.
    function vietnameseRuns(text) {
        const runs = [];
        let run = null;
        for (const match of text.matchAll(/[\p{L}\p{M}]+/gu)) {
            const word = match[0].toLowerCase();
            const plain = word.normalize("NFD").replace(VIETNAMESE_MARKS, "").replaceAll("đ", "d");
            const accented = plain !== word;
            const abbreviation = word === "đc";
            const fits = abbreviation
                || (VIETNAMESE_SYLLABLE.test(plain) && (accented || !ENGLISH_LOOKALIKES.has(plain)));
            if (!fits) {
                run = null;
                continue;
            }
            if (!run || text.slice(run.end, match.index).trim()) {
                run = { start: match.index, end: match.index, accented: false };
                runs.push(run);
            }
            run.end = match.index + match[0].length;
            run.accented ||= accented;
        }
        return runs.filter((candidate) => candidate.accented);
    }

    function markVietnamese(root) {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        const textNodes = [];
        while (walker.nextNode()) textNodes.push(walker.currentNode);
        for (const textNode of textNodes) {
            for (const { start, end } of vietnameseRuns(textNode.data).reverse()) {
                const phrase = textNode.splitText(start);
                phrase.splitText(end - start);
                const span = document.createElement("span");
                span.lang = "vi";
                phrase.replaceWith(span);
                span.append(phrase);
            }
        }
    }

    function richContent(xmlNode, type) {
        const rich = [...xmlNode.children].find(
            (child) => child.localName === "richcontent" && child.getAttribute("TYPE") === type,
        );
        if (!rich) return null;
        const body = rich.getElementsByTagName("body")[0] ?? rich;
        return sanitize(body);
    }

    // Freeplane's on-disk format for node tags is undocumented, so any of the plausible spellings counts.
    function isPrivate(xmlNode) {
        const mentionsPrivate = (value) => /(^|[\s,;:])private($|[\s,;:])/i.test(value ?? "");
        if (mentionsPrivate(xmlNode.getAttribute("TAGS"))) return true;
        return [...xmlNode.children].some((child) => {
            const name = child.localName;
            if (name === "attribute") return mentionsPrivate(child.getAttribute("NAME"));
            if (name === "tags" || name === "tag") {
                return mentionsPrivate(child.textContent)
                    || [...child.getElementsByTagName("*"), child].some(
                        (tag) => [...tag.attributes].some((attr) => mentionsPrivate(attr.value)),
                    );
            }
            return false;
        });
    }

    function toNode(xmlNode) {
        const rich = richContent(xmlNode, "NODE");
        const notes = [richContent(xmlNode, "DETAILS"), richContent(xmlNode, "NOTE")].filter(Boolean);
        const note = notes.length ? document.createDocumentFragment() : null;
        note?.append(...notes);
        const rawText = xmlNode.getAttribute("TEXT") ?? rich?.textContent ?? "";
        return {
            text: rawText.replace(/\s+/g, " ").trim(),
            rich,
            note,
            children: [...xmlNode.children]
                .filter((child) => child.localName === "node" && !isPrivate(child))
                .map(toNode),
        };
    }

    function parse(xmlText) {
        const xml = new DOMParser().parseFromString(xmlText, "application/xml");
        if (xml.getElementsByTagName("parsererror").length) throw new Error("The mindmap file is not valid XML.");
        const rootNode = [...xml.documentElement.children].find((child) => child.localName === "node");
        if (!rootNode) throw new Error("The mindmap file has no root node.");
        return toNode(rootNode);
    }

    function count(node) {
        return 1 + node.children.reduce((sum, child) => sum + count(child), 0);
    }

    function renderList(nodes, entries) {
        const list = document.createElement("ul");
        list.className = "mindmap-branch";
        for (const node of nodes) {
            const item = document.createElement("li");
            item.className = "mindmap-item";
            const title = document.createElement("span");
            title.className = "mindmap-title";
            title.append(node.rich ? node.rich.cloneNode(true) : node.text);
            markVietnamese(title);

            const note = node.note && document.createElement("div");
            if (note) {
                note.className = "mindmap-note";
                note.append(node.note.cloneNode(true));
                markVietnamese(note);
            }

            let details = null;
            if (note || node.children.length) {
                details = document.createElement("details");
                const summary = document.createElement("summary");
                summary.append(title);
                details.append(summary);
                if (note) details.append(note);
                if (node.children.length) details.append(renderList(node.children, entries));
                item.append(details);
            } else {
                item.append(title);
            }

            const searchText = `${node.text} ${note?.textContent ?? ""}`.toLowerCase();
            entries.push({ item, details, searchText });
            list.append(item);
        }
        return list;
    }

    function filter(entries, query) {
        const needle = query.trim().toLowerCase();
        let matches = 0;
        for (const entry of entries) {
            entry.item.hidden = Boolean(needle);
            entry.item.classList.remove("mindmap-match");
            if (entry.details) entry.details.open = false;
        }
        if (!needle) return null;

        for (const entry of entries) {
            if (!entry.searchText.includes(needle)) continue;
            matches++;
            entry.item.classList.add("mindmap-match");
            for (const descendant of entry.item.querySelectorAll(".mindmap-item")) descendant.hidden = false;
            for (let el = entry.item; el && !el.classList.contains("mindmap-tree"); el = el.parentElement) {
                if (el.localName === "li") el.hidden = false;
                if (el.localName === "details" && el !== entry.details) el.open = true;
            }
        }
        return matches;
    }

    async function init(container) {
        const status = container.querySelector(".mindmap-status");
        const tree = container.querySelector(".mindmap-tree");
        const search = container.querySelector("input[type=search]");
        try {
            const response = await fetch(container.dataset.src);
            if (!response.ok) throw new Error(`Could not load the mindmap (HTTP ${response.status}).`);
            const root = parse(await response.text());
            const entries = [];
            tree.replaceChildren(renderList(root.children, entries));
            const total = count(root) - 1;
            const totalLabel = `${total} entries.`;
            status.textContent = totalLabel;

            container.querySelector(".mindmap-tools").hidden = false;
            container.querySelector("[data-action=expand]").addEventListener("click", () => {
                for (const entry of entries) if (entry.details && !entry.item.hidden) entry.details.open = true;
            });
            container.querySelector("[data-action=collapse]").addEventListener("click", () => {
                for (const entry of entries) if (entry.details) entry.details.open = false;
            });

            let timer;
            search.addEventListener("input", () => {
                clearTimeout(timer);
                timer = setTimeout(() => {
                    const matches = filter(entries, search.value);
                    status.textContent = matches === null
                        ? totalLabel
                        : `${matches} ${matches === 1 ? "entry matches" : "entries match"} “${search.value.trim()}”.`;
                }, 150);
            });
        } catch (error) {
            status.textContent = location.protocol === "file:"
                ? "The mindmap can't load from a file opened directly. Run `python3 -m http.server` in the site folder and open http://localhost:8000/mindmap.html."
                : error.message;
        }
    }

    return { parse, count, markVietnamese, renderList, filter, init };
})();

const mindmapContainer = document.querySelector("[data-mindmap]");
if (mindmapContainer) Mindmap.init(mindmapContainer);
