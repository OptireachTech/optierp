// A reminder opens a list page with the record's id in the query (e.g. /secretarial/tasks?task=…).
// Rows carry data-row-id; this scrolls the named row into view and rings it for a few seconds. The
// list loads asynchronously, so it looks a few times before giving up (the row may belong to another
// entity than the one picked, in which case nothing happens).
import { onMounted } from "vue";
import { useRoute } from "vue-router";

const RING = ["ring-2", "ring-blue-500", "ring-offset-2"];

export function useRowHighlight(queryKey: string): void {
  const route = useRoute();
  onMounted(() => {
    const wanted = route.query[queryKey];
    if (typeof wanted !== "string" || !wanted) return;
    let tries = 0;
    const look = (): void => {
      const el = document.querySelector<HTMLElement>(`[data-row-id="${CSS.escape(wanted)}"]`);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.classList.add(...RING);
        setTimeout(() => el.classList.remove(...RING), 4000);
        return;
      }
      if (++tries < 20) setTimeout(look, 250);
    };
    look();
  });
}
