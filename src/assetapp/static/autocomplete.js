/* Inline completion for <input data-autocomplete list="...">.
 *
 * As the user types, the best match from the input's <datalist> fills in
 * after the caret, with the added letters selected:
 *   - typing on replaces them, and completes again;
 *   - Backspace or Delete removes them;
 *   - Tab or the Right arrow keeps them; Enter keeps them without submitting;
 *   - Escape takes back the last completion.
 *
 * The best match is a brand equal to the typed text ignoring case, or else
 * the first option that starts with it. The server lists the options best
 * first (brands.ranked_brands). The letters typed take the brand's spelling,
 * so "le" shows as "Le|novo". Without JavaScript the <datalist> still
 * suggests, and any text can still be saved.
 */
(() => {
  "use strict";

  function bestMatch(options, typed) {
    const prefix = typed.toLowerCase();
    let first = null;
    for (const { value } of options) {
      const candidate = value.toLowerCase();
      if (candidate === prefix) return value;
      if (first === null && candidate.startsWith(prefix)) first = value;
    }
    return first;
  }

  function enhance(input) {
    const list = input.list;
    if (!list) return;
    input.setAttribute("aria-autocomplete", "both");
    let typed = null; // what the user typed, while a completion is selected after it

    // True while the selection is still exactly the letters we added.
    const completing = () =>
      typed !== null &&
      input.selectionStart === typed.length &&
      input.selectionEnd === input.value.length &&
      input.selectionStart < input.selectionEnd;

    input.addEventListener("input", (event) => {
      typed = null;
      // Only plain typing completes: not deleting, pasting, picking a
      // suggestion, or composing with an input method.
      if (event.inputType !== "insertText" || event.isComposing) return;
      const text = input.value;
      const end = text.length;
      if (!text.trim() || input.selectionStart !== end || input.selectionEnd !== end) return;
      const match = bestMatch(list.options, text);
      if (match === null || match === text) return;
      input.value = match;
      input.setSelectionRange(end, match.length);
      if (match.length > end) typed = text;
    });

    input.addEventListener("keydown", (event) => {
      if (!completing()) return;
      if (event.key === "Enter") {
        event.preventDefault();
        input.setSelectionRange(input.value.length, input.value.length);
        typed = null;
      } else if (event.key === "Escape") {
        event.preventDefault();
        input.value = typed;
        typed = null;
      }
    });
  }

  document.querySelectorAll("input[data-autocomplete][list]").forEach(enhance);
})();
