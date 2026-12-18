// Module 03 — Stock Pinia store: items, warehouses, item groups, price lists.

import { defineStore } from "pinia";
import { api } from "@/api/client";
import type { ListResponse } from "@/types/core";
import type { Item, ItemGroup, ItemListItem, ItemRate, PriceList, Warehouse } from "@/types/stock";

interface StockState {
  items: ItemListItem[];
  // how many (enabled) items the company has; when more than were loaded, pickers also
  // search the server so an item past the first page can still be found
  itemsTotal: number;
  warehouses: Warehouse[];
  itemGroups: ItemGroup[];
  priceLists: PriceList[];
}

export const useStockStore = defineStore("stock", {
  state: (): StockState => ({
    items: [],
    itemsTotal: 0,
    warehouses: [],
    itemGroups: [],
    priceLists: [],
  }),
  getters: {
    leafWarehouses: (state) => state.warehouses.filter((w) => !w.is_group && !w.disabled),
    itemOptions: (state) =>
      state.items
        .filter((i) => !i.disabled)
        .map((i) => ({ value: i.id, label: `${i.item_code} — ${i.item_name}` })),
  },
  actions: {
    async fetchItems(): Promise<void> {
      const resp = await api.get<ListResponse<ItemListItem>>("/items", {
        params: { page_size: 200 },
      });
      // keep items merged in by searchItems (they are not on the first page)
      const loaded = new Set(resp.data.items.map((i) => i.id));
      this.items = [...resp.data.items, ...this.items.filter((i) => !loaded.has(i.id))];
      this.itemsTotal = resp.data.total ?? resp.data.items.length;
    },
    // Server-side item search (code or name). Only the first 200 items are loaded up front, so a
    // picker typing a code past that page would otherwise find nothing. Results are merged into
    // `items`, which makes them appear in `itemOptions` (and so in every picker) at once.
    async searchItems(query: string): Promise<void> {
      const q = query.trim();
      if (!q || this.items.length >= this.itemsTotal) return;
      const resp = await api.get<ListResponse<ItemListItem>>("/items", {
        params: { search: q, page_size: 50 },
      });
      const known = new Set(this.items.map((i) => i.id));
      const fresh = resp.data.items.filter((i) => !known.has(i.id));
      if (fresh.length) this.items = [...this.items, ...fresh];
    },
    async fetchWarehouses(): Promise<void> {
      const resp = await api.get<Warehouse[]>("/warehouses");
      this.warehouses = resp.data;
    },
    async fetchItemGroups(): Promise<void> {
      const resp = await api.get<ItemGroup[]>("/item-groups");
      this.itemGroups = resp.data;
    },
    async fetchPriceLists(): Promise<void> {
      const resp = await api.get<PriceList[]>("/price-lists");
      this.priceLists = resp.data;
    },
    async createItem(payload: Record<string, unknown>): Promise<Item> {
      const resp = await api.post<Item>("/items", payload);
      await this.fetchItems();
      return resp.data;
    },
    async createWarehouse(name: string): Promise<Warehouse> {
      const resp = await api.post<Warehouse>("/warehouses", { warehouse_name: name });
      await this.fetchWarehouses();
      return resp.data;
    },
    async resolveItemRate(itemId: string, buying: boolean): Promise<ItemRate> {
      const resp = await api.get<ItemRate>(`/items/${itemId}/rate`, { params: { buying } });
      return resp.data;
    },
    // Multi-UOM (Phase 4): the UOMs an item allows on a line (stock + buy + sell),
    // and the stock-units-per-1 conversion factor for a chosen UOM.
    uomOptionsFor(itemId: string): { value: string; label: string }[] {
      const it = this.items.find((i) => i.id === itemId);
      if (!it) return [];
      const seen = new Set<string>();
      return [it.stock_uom, it.purchase_uom, it.sales_uom]
        .filter((u): u is string => !!u && !seen.has(u) && !!seen.add(u))
        .map((u) => ({ value: u, label: u }));
    },
    uomFactor(itemId: string, uom: string | null | undefined): number {
      const it = this.items.find((i) => i.id === itemId);
      if (!it || !uom || uom === it.stock_uom) return 1;
      if (it.purchase_uom && uom === it.purchase_uom) return Number(it.purchase_uom_factor) || 1;
      if (it.sales_uom && uom === it.sales_uom) return Number(it.sales_uom_factor) || 1;
      return 1;
    },
  },
});
