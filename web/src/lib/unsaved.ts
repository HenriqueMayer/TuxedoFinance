/**
 * What the owner typed in a window and did not save.
 *
 * A window notes the text of a field before its first change (`watch`). A
 * field is unsaved while its text is another one, so a text that was typed
 * and deleted asks nothing. A part that keeps its changes outside its fields,
 * such as the sheet, marks its element with `data-unsaved`.
 */

type TextField = HTMLInputElement | HTMLTextAreaElement;

const before = new Map<TextField, string | null>();
/** Windows whose text the owner chose to discard, or whose work is done. */
const released = new WeakSet<Element>();
let submitted: HTMLFormElement | null = null;

const TEXT_TYPES = new Set(["text", "number", "date", "email", "tel", "url"]);

function textField(target: EventTarget | null): TextField | null {
  if (target instanceof HTMLTextAreaElement) return target;
  if (target instanceof HTMLInputElement && TEXT_TYPES.has(target.type)) return target;
  return null;
}

/** Note what is typed inside `root`. Returns the function that stops it. */
export function watch(root: HTMLElement): () => void {
  function note(event: Event) {
    const field = textField(event.target);
    if (field && !before.has(field)) before.set(field, field.value);
  }
  function changed(event: Event) {
    // A browser that fills a field by itself can skip the event before the change.
    const field = textField(event.target);
    if (field && !before.has(field)) before.set(field, null);
  }
  function submit(event: Event) {
    submitted = event.target instanceof HTMLFormElement ? event.target : null;
  }
  root.addEventListener("beforeinput", note, true);
  root.addEventListener("input", changed, true);
  root.addEventListener("submit", submit, true);
  return () => {
    root.removeEventListener("beforeinput", note, true);
    root.removeEventListener("input", changed, true);
    root.removeEventListener("submit", submit, true);
  };
}

/** Whether `root` holds a text that was typed and not saved. */
export function hasUnsaved(root: Element | Document = document): boolean {
  if (root instanceof Element && released.has(root)) return false;
  for (const [field, text] of before) {
    if (!field.isConnected) before.delete(field);
    else if (root.contains(field) && field.value !== text && !isReleased(field)) return true;
  }
  return [...root.querySelectorAll("[data-unsaved]")].some((element) => !isReleased(element));
}

function isReleased(element: Element): boolean {
  const window = element.closest("dialog");
  return window !== null && released.has(window);
}

/** A save worked: the form that was sent holds nothing unsaved. */
export function forgetSubmitted() {
  if (!submitted) return;
  for (const field of before.keys()) if (submitted.contains(field)) before.delete(field);
  submitted = null;
}

/** Let a window close without a question. */
export function release(window: Element) {
  released.add(window);
}

/** Let every open window go: the work of the window on top is done, or the page starts again. */
export function releaseAll() {
  for (const window of document.querySelectorAll("dialog[open]")) released.add(window);
}
