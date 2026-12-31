import { useEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { Compartment, EditorState } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import { indentWithTab } from "@codemirror/commands";
import { HighlightStyle, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { tags as t } from "@lezer/highlight";
import { python } from "@codemirror/lang-python";
import { cpp } from "@codemirror/lang-cpp";
import { rust } from "@codemirror/lang-rust";

const LANG = { python: python(), c: cpp(), cpp: cpp(), rust: rust() };
const look = EditorView.theme({
  "&": { height: "100%", backgroundColor: "#0a0f24", color: "#ccd0d8", fontSize: "13px" }, "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: '"JetBrains Mono",Consolas,monospace', fontVariantLigatures: "none" }, ".cm-content": { caretColor: "#a9b8ff" }, ".cm-cursor": { borderLeftColor: "#a9b8ff" },
  ".cm-gutters": { backgroundColor: "#0a0f24", color: "#7b8291", border: "none" }, ".cm-activeLine": { backgroundColor: "#ffffff09" }, ".cm-activeLineGutter": { backgroundColor: "#ffffff09", color: "#f2efe9" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground": { backgroundColor: "#a9b8ff38" }, ".cm-selectionMatch": { backgroundColor: "#a9b8ff22" }, "&.cm-focused .cm-matchingBracket": { backgroundColor: "#a9b8ff33" },
  ".cm-tooltip, .cm-panels": { backgroundColor: "#151c3d", color: "#ccd0d8", border: "1px solid #363c48" }, ".cm-tooltip-autocomplete > ul > li[aria-selected]": { backgroundColor: "#2a2f39", color: "#f2efe9" }, ".cm-foldPlaceholder": { backgroundColor: "#1a1e26", color: "#a6abb5", border: "none" },
}, { dark: true });
const ink = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.modifier, t.operatorKeyword, t.definitionKeyword, t.processingInstruction], color: "#a9b8ff" }, { tag: [t.comment, t.meta], color: "#8d93a0" },
  { tag: [t.string, t.number, t.bool, t.null, t.character], color: "#d8c39a" }, { tag: [t.function(t.variableName), t.function(t.propertyName), t.typeName, t.className], color: "#f2efe9" }, { tag: t.invalid, color: "#ff6b68" },
]);

// what can follow `d.`
const names = fields => c => { const w = c.matchBefore(/\bd(\.|->)\w*/); if (!w) return null; return { from: w.from + w.text.search(/\.|>/) + 1, options: [...fields.current.map(f => ({ label: f.name, type: "property", info: f.says })), ...[["n", "Number of days known"], ["ahead", "Trading days until the next decision"], ["ticker", "Name of the share"], ["today", "The date of today, such as 20260131"]].map(([label, info]) => ({ label, type: "property", info }))] }; };

export function Editor({ code, lang, fields, change, run, api }) {
  const box = useRef(), view = useRef(), now = useRef({}), list = useRef(fields), kind = useRef(new Compartment());
  now.current = { change, run }; list.current = fields;
  useEffect(() => {
    const v = view.current = new EditorView({ parent: box.current, state: EditorState.create({ doc: code, extensions: [keymap.of([{ key: "Mod-Enter", run: () => { now.current.run(); return true; } }, indentWithTab]), basicSetup, look, syntaxHighlighting(ink), indentUnit.of("    "), kind.current.of(LANG[lang]), EditorState.languageData.of(() => [{ autocomplete: names(list) }]), EditorView.contentAttributes.of({ "aria-label": "Code of the predictor" }), EditorView.updateListener.of(u => { if (u.docChanged) now.current.change(u.state.doc.toString()); })] }) });
    api.current = t => { v.dispatch(v.state.replaceSelection(t)); v.focus(); };
    return () => v.destroy();
  }, []);
  useEffect(() => { const v = view.current; v.dispatch({ effects: kind.current.reconfigure(LANG[lang]) }); if (v.state.doc.toString() !== code) v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: code } }); }, [code, lang]);
  return <div ref={box} className="h-full overflow-hidden" />;
}
