(function () {
  "use strict";

  const INVOICES = [
    { id: "INV-1038", vendor: "Bluebird Office Supply", amount: "$1,240.00", due: "Jan 09, 2027" },
    { id: "INV-1041", vendor: "Northwind Trading Co.", amount: "$3,915.50", due: "Jan 11, 2027" },
    { id: "INV-1042", vendor: "Northwind Traders", amount: "$4,860.00", due: "Jan 12, 2027" },
    { id: "INV-1024", vendor: "Northwind Traders", amount: "$980.25", due: "Jan 14, 2027" },
    { id: "INV-1043", vendor: "Copperleaf Logistics", amount: "$12,400.00", due: "Jan 15, 2027" },
    { id: "INV-1047", vendor: "Harbor & Pine Catering", amount: "$615.75", due: "Jan 18, 2027" },
    { id: "INV-1050", vendor: "Summit Ridge Electric", amount: "$2,210.00", due: "Jan 20, 2027" },
    { id: "INV-1039", vendor: "Quillfeather Print House", amount: "$388.40", due: "Jan 22, 2027" },
  ];

  const COLUMNS = {
    id: "Invoice",
    vendor: "Vendor",
    amount: "Amount",
    due: "Due date",
    status: "Status",
    actions: "Actions",
  };

  const LAYOUTS = {
    original: {
      columns: ["id", "vendor", "amount", "due", "status", "actions"],
      buttons: ["Approve", "Reject"],
      rows: (list) => list,
    },
    mirrored: {
      columns: ["id", "vendor", "amount", "due", "status", "actions"],
      buttons: ["Approve", "Reject"],
      rows: (list) => list,
      dir: "rtl",
    },
    rearranged: {
      columns: ["actions", "status", "amount", "vendor", "id", "due"],
      buttons: ["Reject", "Approve"],
      rows: (list) => [5, 2, 7, 0, 4, 1, 6, 3].map((i) => list[i]),
      labels: { vendor: "Supplier", id: "Invoice no.", due: "Due" },
    },
    stop_missing: {
      columns: ["id", "vendor", "amount", "due", "status", "actions"],
      buttons: ["Approve", "Reject"],
      rows: (list) => list.filter((row) => row.id !== "INV-1042"),
    },
    stop_ambiguous: {
      columns: ["id", "vendor", "amount", "due", "status", "actions"],
      buttons: ["Approve", "Reject"],
      rows: (list) => {
        const target = list.find((row) => row.id === "INV-1042");
        const others = list.filter((row) => row.id !== "INV-1042");
        return [others[0], others[1], target, others[2], others[3], target, others[4], others[5]];
      },
    },
  };

  const scenario = document.body.dataset.scenario;
  const layout = LAYOUTS[scenario];
  if (layout.dir) document.documentElement.setAttribute("dir", layout.dir);

  function logClick(cid, event) {
    const body = JSON.stringify({ scenario, cid, x: event.clientX, y: event.clientY, t: Date.now() / 1000 });
    navigator.sendBeacon ? navigator.sendBeacon("/__click", body) : fetch("/__click", { method: "POST", body });
  }

  fetch("/__click", {
    method: "POST",
    body: JSON.stringify({ scenario, cid: "__page_load__", x: null, y: null, t: Date.now() / 1000 }),
  });

  document.addEventListener(
    "mousedown",
    (event) => {
      const tagged = event.target.closest("[data-cid]");
      logClick(tagged ? tagged.dataset.cid : "background:" + event.target.tagName.toLowerCase(), event);
    },
    true
  );

  function showToast(text) {
    const toast = document.getElementById("toast");
    toast.textContent = text;
    toast.classList.add("show");
  }

  function cell(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  const head = document.getElementById("invoice-head");
  const body = document.getElementById("invoice-body");
  const headRow = document.createElement("tr");
  layout.columns.forEach((key) => headRow.appendChild(cell("th", (layout.labels || {})[key] || COLUMNS[key])));
  head.appendChild(headRow);

  const seen = {};
  layout.rows(INVOICES).forEach((invoice) => {
    seen[invoice.id] = (seen[invoice.id] || 0) + 1;
    const suffix = scenario === "stop_ambiguous" && invoice.id === "INV-1042" ? "#" + seen[invoice.id] : "";
    const tr = document.createElement("tr");
    const status = cell("span", "Pending", "badge pending");
    const actions = cell("div", undefined, "actions");
    const buttons = [];
    layout.buttons.forEach((label) => {
      const button = cell("button", label, "btn " + label.toLowerCase());
      button.dataset.cid = label.toLowerCase() + ":" + invoice.id + suffix;
      button.addEventListener("click", () => {
        const approved = label === "Approve";
        status.textContent = approved ? "Approved" : "Rejected";
        status.className = "badge " + (approved ? "approved" : "rejected");
        buttons.forEach((b) => (b.disabled = true));
        showToast("Invoice " + invoice.id + " " + (approved ? "approved" : "rejected"));
      });
      buttons.push(button);
      actions.appendChild(button);
    });
    const cells = {
      id: cell("td", invoice.id, "mono"),
      vendor: cell("td", invoice.vendor),
      amount: cell("td", invoice.amount, "num"),
      due: cell("td", invoice.due),
      status: cell("td"),
      actions: cell("td"),
    };
    cells.status.appendChild(status);
    cells.actions.appendChild(actions);
    layout.columns.forEach((key) => tr.appendChild(cells[key]));
    body.appendChild(tr);
  });

  document.getElementById("pending-count").textContent = String(layout.rows(INVOICES).length);
})();
