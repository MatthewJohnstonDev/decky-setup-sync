/** Where the user was in a list that is about to be unmounted. */
export interface ListFocus {
  row: string;
  /** Position of the focused control inside the row. */
  control: number;
}

interface Node {
  dataset?: { row?: string };
  closest(selector: string): Node | null;
  querySelectorAll(selector: string): ArrayLike<Node>;
}

export function recordFocus(focus: ListFocus, target: Node) {
  const row = target.closest("[data-row]");
  if (!row) return;
  focus.row = row.dataset?.row ?? "";
  focus.control = Array.from(row.querySelectorAll("*")).indexOf(target);
}

/** The control to focus again, or undefined when its row is gone. */
export function findFocus(focus: ListFocus, list: Node): Node | undefined {
  const row = Array.from(list.querySelectorAll("[data-row]")).find(node => node.dataset?.row === focus.row);
  return row && Array.from(row.querySelectorAll("*"))[focus.control];
}
