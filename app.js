const LIST_STORAGE_KEY = "boodschappenwijzer.shopping-list.v1";
const OVERRIDE_STORAGE_KEY = "boodschappenwijzer.match-overrides.v1";
const OFFER_PREVIEW_LIMIT = 40;
const OFFER_SEARCH_LIMIT = 80;

const state = {
  catalog: [],
  productsById: new Map(),
  retailers: {},
  offersByProduct: new Map(),
  items: [],
  overrides: {},
  storageAvailable: true,
};

const elements = {
  app: document.querySelector("#app-content"),
  error: document.querySelector("#app-error"),
  storageNotice: document.querySelector("#storage-notice"),
  snapshotStatus: document.querySelector("#snapshot-status"),
  loading: document.querySelector("#loading-status"),
  catalog: document.querySelector("#catalog-categories"),
  catalogCount: document.querySelector("#catalog-count"),
  productSearch: document.querySelector("#product-search"),
  shoppingList: document.querySelector("#shopping-list"),
  listCount: document.querySelector("#list-count"),
  comparisonResults: document.querySelector("#comparison-results"),
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function readStorage(key, fallback) {
  try {
    const stored = localStorage.getItem(key);
    return stored === null ? fallback : JSON.parse(stored);
  } catch {
    state.storageAvailable = false;
    return fallback;
  }
}

function writeStorage(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    state.storageAvailable = false;
    showStorageNotice();
  }
}

function showStorageNotice() {
  if (!state.storageAvailable) {
    elements.storageNotice.hidden = false;
    elements.storageNotice.textContent = "Opslaan op dit apparaat is niet beschikbaar. Je wijzigingen blijven alleen bewaard zolang deze pagina openstaat.";
  }
}

function normalizeText(value) {
  return String(value ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function containsPhrase(text, phrase) {
  const normalizedText = ` ${normalizeText(text)} `;
  const normalizedPhrase = ` ${normalizeText(phrase)} `;
  return normalizedPhrase.trim() !== "" && normalizedText.includes(normalizedPhrase);
}

function extractAttributes(name) {
  const normalized = normalizeText(name);
  const attributes = {};
  if (/\bhalf\s*vol(?:le)?\b/.test(normalized)) {
    attributes.milkFat = "semi-skimmed";
  } else if (/\bvol(?:le)?\b/.test(normalized)) {
    attributes.milkFat = "whole";
  } else if (/\bmager(?:e)?\b/.test(normalized)) {
    attributes.milkFat = "skimmed";
  }

  if (/\b(diepvries|bevroren|frozen)\b/.test(normalized)) {
    attributes.storage = "frozen";
  } else if (/\b(vers|verse|koelvers|fresh)\b/.test(normalized)) {
    attributes.storage = "fresh";
  }

  if (/\bscharrel\b/.test(normalized)) attributes.eggHousing = "scharrel";
  if (/\b(rode|red)\b/.test(normalized)) {
    attributes.onionColor = "red";
  } else if (/\b(gele|yellow)\b/.test(normalized)) {
    attributes.onionColor = "yellow";
  }
  return attributes;
}

function preparedOffer(offer) {
  return { ...offer, _normalizedName: normalizeText(offer.name), _inferredAttributes: extractAttributes(offer.name) };
}

function isEquivalent(product, offer) {
  const normalizedName = ` ${offer._normalizedName ?? normalizeText(offer.name)} `;
  if (!offer.name || !product._aliases.some((alias) => normalizedName.includes(` ${alias} `))) return false;
  const attributes = { ...offer._inferredAttributes, ...(offer.attributes ?? {}) };
  for (const [key, expected] of Object.entries(product.attributes ?? {})) {
    const actual = attributes[key];
    if (actual !== undefined && actual !== expected) return false;
    if ((product.strictAttributes ?? []).includes(key) && actual === undefined) return false;
  }
  return true;
}

const UNIT_FACTORS = {
  g: ["kg", 0.001], gr: ["kg", 0.001], gram: ["kg", 0.001], grammen: ["kg", 0.001],
  kg: ["kg", 1], kilogram: ["kg", 1], kilogrammen: ["kg", 1],
  ml: ["l", 0.001], milliliter: ["l", 0.001], millilitre: ["l", 0.001], cl: ["l", 0.01],
  l: ["l", 1], lt: ["l", 1], liter: ["l", 1], litre: ["l", 1],
  stuk: ["stuk", 1], stuks: ["stuk", 1], st: ["stuk", 1], pc: ["stuk", 1], pcs: ["stuk", 1],
  piece: ["stuk", 1], pieces: ["stuk", 1],
};

function parsePackageQuantity(text) {
  if (typeof text !== "string" || !text.trim()) return null;
  const normalized = text.trim().toLowerCase().replace(/\s+/g, " ");
  if (normalized === "per stuk") return { amount: 1, unit: "stuk" };
  const multipack = normalized.match(/^(\d+)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*([a-z]+)$/i);
  const match = multipack ?? normalized.match(/^(\d+(?:[.,]\d+)?)\s*([a-z]+)$/i);
  if (!match) return null;
  const amount = Number((multipack ? match[2] : match[1]).replace(",", "."));
  const unit = multipack ? match[3] : match[2];
  const factor = UNIT_FACTORS[unit];
  const total = amount * (multipack ? Number(match[1]) : 1);
  if (!factor || !Number.isFinite(total) || total <= 0) return null;
  return { amount: total * factor[1], unit: factor[0] };
}

function requiredPackageCount(quantity, packageAmount) {
  const ratio = quantity / packageAmount;
  const nearestPackageCount = Math.round(ratio);
  return Math.abs(ratio - nearestPackageCount) < 1e-10
    ? nearestPackageCount
    : Math.ceil(ratio);
}

function offerCost(product, offer, quantity) {
  const hasComparableDate = (offer.priceStatus === "observed" && Boolean(offer.priceObservationDate))
    || (offer.priceStatus === "undated" && !offer.priceObservationDate);
  if (!hasComparableDate || typeof offer.priceEUR !== "number" || !Number.isFinite(offer.priceEUR) || offer.priceEUR < 0 || !Number.isFinite(quantity) || quantity <= 0) return null;
  const packageQuantity = parsePackageQuantity(offer.packageSizeText);
  if (!packageQuantity || packageQuantity.unit !== product.baseUnit) return null;
  const packageCount = requiredPackageCount(quantity, packageQuantity.amount);
  if (!Number.isFinite(packageCount) || packageCount < 1) return null;
  const promotion = offer.promotion;
  const currentDate = new Date();
  const today = `${currentDate.getFullYear()}-${String(currentDate.getMonth() + 1).padStart(2, "0")}-${String(currentDate.getDate()).padStart(2, "0")}`;
  const promotionApplies = promotion
    && promotion.validFrom <= today
    && today <= promotion.validUntil
    && packageCount >= Number(promotion.minimumPackages ?? 1)
    && !promotion.memberRequired
    && Number.isFinite(Number(promotion.pricePerPackageEUR))
    && Number(promotion.pricePerPackageEUR) >= 0;
  const price = promotionApplies ? Number(promotion.pricePerPackageEUR) : Number(offer.priceEUR);
  const total = Number((price * packageCount).toFixed(2));
  return {
    total,
    regularTotal: Number((offer.priceEUR * packageCount).toFixed(2)),
    packageCount,
    packageSize: packageQuantity.amount,
    unitPrice: total / packageCount / packageQuantity.amount,
    promotionApplied: Boolean(promotionApplies),
  };
}

function brandMatches(offer, brand) {
  if (!brand) return true;
  if (offer.brand && normalizeText(offer.brand) === normalizeText(brand)) return true;
  return containsPhrase(offer.name, brand);
}

function listEntry(productId) {
  return state.items.find((item) => item.product_id === productId);
}

function getCandidates(product, retailerId) {
  return state.offersByProduct.get(`${product.id}:${retailerId}`) ?? [];
}

function rankCandidates(product, item, retailerId) {
  const candidates = getCandidates(product, retailerId);
  const hasBrandPreference = item.preference === "brand";
  const brand = hasBrandPreference ? String(item.brand ?? "").trim() : "";
  if (hasBrandPreference && !brand) return [];
  const automatic = brand ? candidates.filter((offer) => brandMatches(offer, brand)) : candidates;
  return automatic
    .map((offer) => ({ offer, cost: offerCost(product, offer, Number(item.quantity)) }))
    .filter((entry) => entry.cost !== null)
    .sort((left, right) => left.cost.total - right.cost.total
      || left.cost.unitPrice - right.cost.unitPrice
      || String(left.offer.id).localeCompare(String(right.offer.id)));
}

function getOverrideKey(productId, retailerId) {
  return `${productId}:${retailerId}`;
}

function overrideOffer(product, retailerId) {
  const overrideId = state.overrides[getOverrideKey(product.id, retailerId)];
  if (!overrideId) return null;
  return getCandidates(product, retailerId).find((offer) => offer.id === overrideId || offer.retailerProductId === overrideId) ?? null;
}

function saveList() {
  writeStorage(LIST_STORAGE_KEY, state.items);
}

function saveOverrides() {
  writeStorage(OVERRIDE_STORAGE_KEY, state.overrides);
}

function renderCatalog() {
  const query = normalizeText(elements.productSearch.value);
  const grouped = new Map();
  for (const product of state.catalog) {
    const searchable = normalizeText(`${product.name} ${product.category} ${(product.aliases ?? []).join(" ")}`);
    if (query && !searchable.includes(query)) continue;
    if (!grouped.has(product.category)) grouped.set(product.category, []);
    grouped.get(product.category).push(product);
  }

  elements.catalogCount.textContent = `${state.catalog.length} producten`;
  if (!grouped.size) {
    elements.catalog.innerHTML = '<p class="empty-state">Geen producten gevonden. Probeer een andere zoekterm.</p>';
    return;
  }

  elements.catalog.innerHTML = [...grouped.entries()].map(([category, products]) => `
    <section class="category-group" aria-label="${escapeHtml(category)}">
      <h3>${escapeHtml(category)}</h3>
      <div class="product-options">
        ${products.map((product) => {
          const added = state.items.some((item) => item.product_id === product.id);
          return `<button class="product-button${added ? " is-added" : ""}" type="button" data-action="add-product" data-product-id="${escapeHtml(product.id)}" ${added ? "disabled" : ""}>
            <span>${escapeHtml(product.name)}</span><span class="product-button-mark" aria-hidden="true">${added ? "✓" : "+"}</span>
          </button>`;
        }).join("")}
      </div>
    </section>`).join("");
}

function formatCurrency(value) {
  return new Intl.NumberFormat("nl-NL", { style: "currency", currency: "EUR" }).format(value);
}

function offerStatus(offer) {
  if (offer.priceStatus === "observed" && offer.priceObservationDate) return `prijsdatum ${escapeHtml(offer.priceObservationDate)}`;
  if (offer.priceStatus === "undated") return "geen individuele prijswaarnemingsdatum";
  if (offer.priceStatus === "missing") return "geen prijs beschikbaar · niet vergelijkbaar";
  if (!offer.priceObservationDate) return "geen prijsdatum · niet vergelijkbaar";
  return "geen geldige prijs · niet vergelijkbaar";
}

function offerLabel(offer, product, item) {
  const cost = offerCost(product, offer, Number(item.quantity));
  const packageSize = offer.packageSizeText ? ` · ${offer.packageSizeText}` : "";
  const brand = offer.brand ? ` · ${offer.brand}` : "";
  const priceDate = offer.priceObservationDate
    ? `prijsdatum ${offer.priceObservationDate}`
    : "zonder individuele waarnemingsdatum";
  const price = cost ? ` · ${formatCurrency(cost.total)} · ${priceDate}` : ` · ${offerStatus(offer)}`;
  return `${offer.name}${brand}${packageSize}${price}`;
}

function renderMatchCard(product, item, retailerId, retailer) {
  const candidates = getCandidates(product, retailerId);
  const ranked = rankCandidates(product, item, retailerId);
  const automatic = ranked[0]?.offer ?? null;
  const savedOverride = overrideOffer(product, retailerId);
  const current = savedOverride ?? automatic;
  const danglingOverride = Boolean(state.overrides[getOverrideKey(product.id, retailerId)] && !savedOverride);
  const noBrand = item.preference === "brand" && !item.brand.trim();
  let matchMessage;
  if (danglingOverride) {
    matchMessage = "Je opgeslagen match staat niet meer in de huidige catalogus; automatisch kiezen is actief.";
  } else if (savedOverride) {
    matchMessage = offerCost(product, savedOverride, Number(item.quantity))
      ? "Handmatige match opgeslagen. Deze wordt gebruikt bij de vergelijking."
      : "Handmatige match opgeslagen, maar deze heeft geen geldige vergelijkbare prijs.";
  } else if (automatic) {
    matchMessage = "Automatische match voor deze voorkeur en hoeveelheid.";
  } else if (noBrand) {
    matchMessage = "Vul een merk in om een automatische merkmatch te zoeken.";
  } else if (candidates.length) {
    matchMessage = "Er is geen geldige vergelijkbare prijs voor deze voorkeur en hoeveelheid.";
  } else {
    matchMessage = "Geen gelijkwaardig product gevonden in deze winkelcatalogus.";
  }

  const searchId = `match-search-${product.id}-${retailerId}`;
  const selectId = `match-select-${product.id}-${retailerId}`;
  const preview = ranked.length ? ranked.map((entry) => entry.offer) : candidates;
  const initialOptions = preview.slice(0, OFFER_PREVIEW_LIMIT);
  if (current && !initialOptions.some((offer) => offer.id === current.id)) initialOptions.unshift(current);
  const options = initialOptions.map((offer) => `<option value="${escapeHtml(offer.id)}" ${savedOverride?.id === offer.id ? "selected" : ""}>${escapeHtml(offerLabel(offer, product, item))}</option>`).join("");
  const automaticLabel = automatic ? `Automatisch · ${automatic.name}` : "Automatisch kiezen";

  return `<section class="retailer-match" data-match-card data-product-id="${escapeHtml(product.id)}" data-retailer-id="${escapeHtml(retailerId)}">
    <div class="retailer-match-heading"><span class="retailer-name">${escapeHtml(retailer.name)}</span><span class="match-message${current && !offerCost(product, current, Number(item.quantity)) ? " is-muted" : ""}">${escapeHtml(matchMessage)}</span></div>
    ${current ? `<p class="current-match"><strong>${savedOverride ? "Gekozen match" : "Huidige match"}:</strong> ${escapeHtml(current.name)}${current.packageSizeText ? ` · ${escapeHtml(current.packageSizeText)}` : ""}${offerCost(product, current, Number(item.quantity)) ? ` · ${formatCurrency(offerCost(product, current, Number(item.quantity)).total)} totaal` : ` · ${escapeHtml(offerStatus(current))}`}</p>` : ""}
    <label class="match-search-label" for="${searchId}">Zoek een ander winkelproduct</label>
    <input id="${searchId}" class="match-search" type="search" data-match-search data-product-id="${escapeHtml(product.id)}" data-retailer-id="${escapeHtml(retailerId)}" placeholder="Zoek op productnaam of merk" autocomplete="off">
    <div class="match-select-row">
      <select id="${selectId}" data-match-select data-product-id="${escapeHtml(product.id)}" data-retailer-id="${escapeHtml(retailerId)}" aria-label="Match voor ${escapeHtml(product.name)} bij ${escapeHtml(retailer.name)}">
        <option value="">${escapeHtml(automaticLabel)}</option>${options}
      </select>
      <button class="text-button" type="button" data-action="reset-match" data-product-id="${escapeHtml(product.id)}" data-retailer-id="${escapeHtml(retailerId)}">Automatisch</button>
    </div>
    <p class="candidate-count" data-candidate-count>${candidates.length ? `${candidates.length} gelijkwaardige kandidaat${candidates.length === 1 ? "" : "en"}.` : ""}</p>
  </section>`;
}

function renderShoppingList() {
  elements.listCount.textContent = String(state.items.length);
  if (!state.items.length) {
    elements.shoppingList.innerHTML = '<div class="empty-list"><span class="empty-list-icon" aria-hidden="true">＋</span><h3>Je lijstje is nog leeg</h3><p>Kies links een product om te beginnen.</p></div>';
    renderComparison();
    return;
  }

  elements.shoppingList.innerHTML = `<ol class="shopping-items">${state.items.map((item) => {
    const product = state.productsById.get(item.product_id);
    if (!product) return "";
    const quantity = escapeHtml(item.quantity);
    const brandPreference = item.preference === "brand";
    const brandId = `brand-${product.id}`;
    return `<li class="shopping-item" data-list-item="${escapeHtml(product.id)}">
      <div class="shopping-item-top">
        <div><h3>${escapeHtml(product.name)}</h3><span class="unit-hint">Hoeveelheid in ${escapeHtml(product.baseUnit)}</span></div>
        <button class="icon-button remove-button" type="button" data-action="remove-product" data-product-id="${escapeHtml(product.id)}" aria-label="${escapeHtml(product.name)} verwijderen">×</button>
      </div>
      <div class="item-controls">
        <label class="quantity-control"><span>Aantal</span><input type="number" min="0.01" step="${product.baseUnit === "stuk" ? "1" : "0.1"}" value="${quantity}" data-quantity data-product-id="${escapeHtml(product.id)}" aria-label="Aantal ${escapeHtml(product.name)} in ${escapeHtml(product.baseUnit)}"></label>
        <label class="preference-control"><span>Voorkeur</span><select data-preference data-product-id="${escapeHtml(product.id)}"><option value="cheapest" ${!brandPreference ? "selected" : ""}>Goedkoopste variant</option><option value="brand" ${brandPreference ? "selected" : ""}>Specifiek merk</option></select></label>
      </div>
      <label class="brand-control" ${brandPreference ? "" : "hidden"} for="${brandId}"><span>Merk</span><input id="${brandId}" type="text" value="${escapeHtml(item.brand ?? "")}" data-brand data-product-id="${escapeHtml(product.id)}" placeholder="Bijvoorbeeld Campina" ${brandPreference ? "required" : "disabled"}></label>
      ${brandPreference && !String(item.brand ?? "").trim() ? '<p class="field-hint">Vul een merk in om deze voorkeur te gebruiken.</p>' : ""}
      <div class="match-list"><h4>Productmatch</h4>${Object.entries(state.retailers).map(([retailerId, retailer]) => renderMatchCard(product, item, retailerId, retailer)).join("")}</div>
    </li>`;
  }).join("")}</ol>`;
  renderComparison();
}

function selectedOffer(product, item, retailerId) {
  return overrideOffer(product, retailerId) ?? rankCandidates(product, item, retailerId)[0]?.offer ?? null;
}

function buildBasketComparison() {
  const retailers = Object.entries(state.retailers).map(([retailerId, retailer]) => {
    const items = state.items.map((item) => {
      const product = state.productsById.get(item.product_id);
      const offer = product ? selectedOffer(product, item, retailerId) : null;
      const cost = product && offer ? offerCost(product, offer, Number(item.quantity)) : null;
      return { item, product, offer, cost };
    });
    const missing = items.filter((entry) => !entry.cost);
    return {
      retailerId,
      retailer,
      items,
      missing,
      total: missing.length ? null : items.reduce((total, entry) => total + entry.cost.total, 0),
    };
  });
  const sharedItems = state.items.filter((item) => retailers.length > 0
    && retailers.every((retailer) => retailer.items.some((entry) => entry.item.product_id === item.product_id && entry.cost)));
  const sharedTotals = retailers.map((retailer) => ({
    ...retailer,
    sharedTotal: retailer.items
      .filter((entry) => sharedItems.some((item) => item.product_id === entry.item.product_id))
      .reduce((total, entry) => total + entry.cost.total, 0),
  }));
  const complete = retailers.filter((retailer) => retailer.total !== null)
    .sort((left, right) => left.total - right.total || left.retailer.name.localeCompare(right.retailer.name, "nl"));
  const incomplete = retailers.filter((retailer) => retailer.total === null)
    .sort((left, right) => left.retailer.name.localeCompare(right.retailer.name, "nl"));
  return { retailers, complete, incomplete, sharedItems, sharedTotals };
}

function packageCalculation(product, item, offer) {
  const packageQuantity = parsePackageQuantity(offer.packageSizeText);
  if (!packageQuantity || packageQuantity.unit !== product.baseUnit) return null;
  return {
    count: requiredPackageCount(Number(item.quantity), packageQuantity.amount),
    size: packageQuantity.amount,
  };
}

function renderPromotionDetail(offer, cost) {
  const promotion = offer.promotion;
  if (!promotion) return "";
  const price = Number(promotion.pricePerPackageEUR);
  const priceText = Number.isFinite(price) ? formatCurrency(price) : "onbekend";
  const minimumPackages = Number(promotion.minimumPackages ?? 1);
  const terms = [
    promotion.terms || "Voorwaarden onbekend",
    minimumPackages > 1 ? `Minimaal ${minimumPackages} verpakkingen` : "",
    promotion.memberRequired ? "Lidmaatschap vereist" : "",
  ].filter(Boolean).map(escapeHtml).join(" · ");
  const status = cost?.promotionApplied ? "Toegepast in totaal." : "Niet toegepast in de berekening.";
  return `<p class="promotion-detail"><strong>Aanbieding:</strong> ${priceText} per verpakking · ${terms} · geldig van ${escapeHtml(promotion.validFrom || "onbekend")} t/m ${escapeHtml(promotion.validUntil || "onbekend")} · ${status}</p>`;
}

function renderBasketDetail(entry) {
  if (!entry.product) return "";
  const { item, product, offer, cost } = entry;
  if (!offer) {
    return `<li class="basket-detail-item"><h4>${escapeHtml(product.name)}</h4><p class="detail-unavailable">Geen vergelijkbare productmatch met een geldige prijs.</p></li>`;
  }
  const packageInfo = packageCalculation(product, item, offer);
  const packageText = packageInfo
    ? `${packageInfo.count} × ${escapeHtml(offer.packageSizeText)} voor ${escapeHtml(item.quantity)} ${escapeHtml(product.baseUnit)}`
    : `Verpakking: ${escapeHtml(offer.packageSizeText || "onbekend")}`;
  const priceText = typeof offer.priceEUR === "number" && Number.isFinite(offer.priceEUR)
    ? formatCurrency(offer.priceEUR)
    : "geen bedrag";
  const observationText = offer.priceObservationDate
    ? `waargenomen op ${escapeHtml(offer.priceObservationDate)}`
    : "geen individuele waarnemingsdatum; bronprijs is meegenomen in de vergelijking";
  return `<li class="basket-detail-item"><h4>${escapeHtml(product.name)}</h4><p><strong>Gekozen match:</strong> ${escapeHtml(offer.name)}${offer.brand ? ` · ${escapeHtml(offer.brand)}` : ""}</p><p>${packageText}.</p>${cost ? `<p class="detail-price">Reguliere prijs: ${priceText} per verpakking · ${observationText}.</p><p class="detail-price">Regulier totaal ${formatCurrency(cost.regularTotal)} · opgenomen totaal ${formatCurrency(cost.total)} (${formatCurrency(cost.unitPrice)} per ${escapeHtml(product.baseUnit)}).</p>` : `<p class="detail-unavailable">Bronprijs: ${priceText} per verpakking · ${escapeHtml(offerStatus(offer))}. Niet opgenomen in de vergelijking.</p>`}${renderPromotionDetail(offer, cost)}</li>`;
}

function renderRankingCard(retailer, rank, cheapestTotal) {
  const isComplete = retailer.total !== null;
  const difference = isComplete ? retailer.total - cheapestTotal : null;
  const status = isComplete
    ? `${retailer.items.length} van ${retailer.items.length} producten beschikbaar`
    : `${retailer.missing.length} van ${retailer.items.length} producten zonder geldige prijs`;
  const missingNames = retailer.missing.map((entry) => entry.product?.name).filter(Boolean);
  const differenceText = !isComplete
    ? ""
    : difference < 0.005
      ? '<p class="ranking-difference">Goedkoopste volledige winkelmand</p>'
      : `<p class="ranking-difference">${formatCurrency(difference)} duurder dan het goedkoopste volledige mandje</p>`;
  return `<li class="ranking-card${isComplete ? " is-complete" : ""}">
    <div class="ranking-card-heading">
      <div><h3>${isComplete ? `${rank}. ` : ""}${escapeHtml(retailer.retailer.name)}</h3><p class="ranking-status">${status}</p></div>
      <div class="ranking-total">${isComplete ? formatCurrency(retailer.total) : "Geen volledig totaal"}</div>
    </div>
    ${differenceText}
    ${missingNames.length ? `<p class="missing-products"><strong>Ontbreekt:</strong> ${missingNames.map(escapeHtml).join(", ")}. Dit mandje kan niet winnen als volledig mandje.</p>` : ""}
    <details class="basket-details"><summary>Toon winkelmanddetails</summary><ol class="basket-detail-list">${retailer.items.map(renderBasketDetail).join("")}</ol></details>
  </li>`;
}

function renderSharedComparison(comparison) {
  if (!comparison.sharedItems.length) {
    return `<section class="shared-comparison" aria-labelledby="shared-comparison-title"><h3 id="shared-comparison-title">Vergelijking op gedeelde producten</h3><p class="shared-copy">Geen producten hebben bij alle winkels een geldige vergelijkingsprijs.</p></section>`;
  }
  const headers = comparison.sharedTotals.map((retailer) => `<th scope="col">${escapeHtml(retailer.retailer.name)}</th>`).join("");
  const rows = comparison.sharedItems.map((item) => {
    const product = state.productsById.get(item.product_id);
    const prices = comparison.sharedTotals.map((retailer) => {
      const entry = retailer.items.find((result) => result.item.product_id === item.product_id);
      return `<td>${formatCurrency(entry.cost.total)}</td>`;
    }).join("");
    return `<tr><th scope="row">${escapeHtml(product?.name ?? item.product_id)}</th>${prices}</tr>`;
  }).join("");
  const totals = comparison.sharedTotals.map((retailer) => `<td>${formatCurrency(retailer.sharedTotal)}</td>`).join("");
  return `<section class="shared-comparison" aria-labelledby="shared-comparison-title"><h3 id="shared-comparison-title">Vergelijking op gedeelde producten</h3><p class="shared-copy">Subtotaal voor ${comparison.sharedItems.length} product${comparison.sharedItems.length === 1 ? "" : "en"} met een geldige prijs bij alle winkels.</p><div class="shared-table-wrap"><table class="shared-table"><thead><tr><th scope="col">Product</th>${headers}</tr></thead><tbody>${rows}</tbody><tfoot><tr><th scope="row">Gedeeld subtotaal</th>${totals}</tr></tfoot></table></div></section>`;
}

function renderComparison() {
  if (!state.items.length) {
    elements.comparisonResults.innerHTML = '<p class="empty-state">Voeg producten toe om de winkels te vergelijken.</p>';
    return;
  }
  const comparison = buildBasketComparison();
  const hasCompleteBaskets = comparison.complete.length > 0;
  const cheapestTotal = hasCompleteBaskets ? comparison.complete[0].total : null;
  const ranking = [
    ...comparison.complete.map((retailer, index) => renderRankingCard(retailer, index + 1, cheapestTotal)),
    ...comparison.incomplete.map((retailer) => renderRankingCard(retailer, null, null)),
  ].join("");
  const notice = hasCompleteBaskets
    ? "Alleen volledige winkelmandjes met geldige prijzen worden gerangschikt. Checkjebon-prijzen zonder individuele waarnemingsdatum zijn inbegrepen; de dataset wordt niet dagelijks bijgewerkt."
    : "Er is geen volledig winkelmandje met geldige prijzen; daarom wordt geen winnaar aangewezen.";
  elements.comparisonResults.innerHTML = `<p class="comparison-notice${hasCompleteBaskets ? " is-success" : ""}">${notice}</p><h3 class="ranking-heading">Ranglijst volledige winkelmandjes</h3><ol class="ranking-list">${ranking}</ol>${renderSharedComparison(comparison)}`;
}

function updateOfferOptions(input) {
  const productId = input.dataset.productId;
  const retailerId = input.dataset.retailerId;
  const product = state.productsById.get(productId);
  const item = listEntry(productId);
  const card = input.closest("[data-match-card]");
  const select = card?.querySelector("[data-match-select]");
  const count = card?.querySelector("[data-candidate-count]");
  if (!product || !item || !select || !count) return;

  const allCandidates = getCandidates(product, retailerId);
  const query = normalizeText(input.value);
  const matched = query
    ? allCandidates.filter((offer) => normalizeText(`${offer.name} ${offer.brand ?? ""} ${offer.retailerProductId ?? ""}`).includes(query))
    : rankCandidates(product, item, retailerId).map((entry) => entry.offer).concat(allCandidates.filter((offer) => !offerCost(product, offer, Number(item.quantity))));
  const unique = [...new Map(matched.map((offer) => [offer.id, offer])).values()];
  const visible = unique.slice(0, query ? OFFER_SEARCH_LIMIT : OFFER_PREVIEW_LIMIT);
  const selectedValue = select.value;
  const saved = overrideOffer(product, retailerId);
  if (saved && !visible.some((offer) => offer.id === saved.id)) visible.unshift(saved);
  const automatic = rankCandidates(product, item, retailerId)[0]?.offer ?? null;
  select.innerHTML = `<option value="">${escapeHtml(automatic ? `Automatisch · ${automatic.name}` : "Automatisch kiezen")}</option>${visible.map((offer) => `<option value="${escapeHtml(offer.id)}">${escapeHtml(offerLabel(offer, product, item))}</option>`).join("")}`;
  if (visible.some((offer) => offer.id === selectedValue)) select.value = selectedValue;
  else if (saved && visible.some((offer) => offer.id === saved.id)) select.value = saved.id;
  const totalMatches = unique.length;
  count.textContent = query
    ? `${totalMatches} resultaat${totalMatches === 1 ? "" : "en"}${totalMatches > visible.length ? ` · eerste ${visible.length} getoond` : ""}`
    : `${allCandidates.length} gelijkwaardige kandidaat${allCandidates.length === 1 ? "" : "en"}. Typ om te zoeken.`;
}

function addProduct(productId) {
  if (state.items.some((item) => item.product_id === productId)) return;
  const product = state.productsById.get(productId);
  if (!product) return;
  state.items.push({ product_id: productId, quantity: product.baseUnit === "stuk" ? "1" : "1", preference: "cheapest", brand: "" });
  saveList();
  renderCatalog();
  renderShoppingList();
}

function removeProduct(productId) {
  state.items = state.items.filter((item) => item.product_id !== productId);
  saveList();
  renderCatalog();
  renderShoppingList();
}

function setOverride(productId, retailerId, offer) {
  const key = getOverrideKey(productId, retailerId);
  if (offer) state.overrides[key] = offer.retailerProductId || offer.id;
  else delete state.overrides[key];
  saveOverrides();
}

function handleClick(event) {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const { action, productId, retailerId } = button.dataset;
  if (action === "add-product") addProduct(productId);
  if (action === "remove-product") removeProduct(productId);
  if (action === "reset-match") {
    setOverride(productId, retailerId, null);
    renderShoppingList();
  }
}

function handleInput(event) {
  const target = event.target;
  if (target === elements.productSearch) {
    renderCatalog();
    return;
  }
  if (target.matches("[data-match-search]")) {
    updateOfferOptions(target);
    return;
  }
  if (target.matches("[data-brand]")) {
    const item = listEntry(target.dataset.productId);
    if (item) {
      item.brand = target.value;
      saveList();
    }
  }
}

function handleChange(event) {
  const target = event.target;
  if (target.matches("[data-quantity]")) {
    const item = listEntry(target.dataset.productId);
    const amount = Number(target.value);
    const product = state.productsById.get(target.dataset.productId);
    if (!item || !product || !Number.isFinite(amount) || amount <= 0 || (product.baseUnit === "stuk" && !Number.isInteger(amount))) {
      target.setAttribute("aria-invalid", "true");
      if (product?.baseUnit === "stuk") target.setCustomValidity("Voer een heel aantal stuks in.");
      return;
    }
    target.removeAttribute("aria-invalid");
    target.setCustomValidity("");
    item.quantity = String(amount);
    saveList();
    renderShoppingList();
  } else if (target.matches("[data-brand]")) {
    const item = listEntry(target.dataset.productId);
    if (!item) return;
    item.brand = target.value;
    saveList();
    renderShoppingList();
  } else if (target.matches("[data-preference]")) {
    const item = listEntry(target.dataset.productId);
    if (!item) return;
    item.preference = target.value;
    if (target.value !== "brand") item.brand = "";
    saveList();
    renderShoppingList();
  } else if (target.matches("[data-match-select]")) {
    const { productId, retailerId } = target.dataset;
    const chosen = getCandidates(state.productsById.get(productId), retailerId).find((offer) => offer.id === target.value);
    setOverride(productId, retailerId, chosen ?? null);
    renderShoppingList();
  }
}

function loadSavedState() {
  const savedItems = readStorage(LIST_STORAGE_KEY, []);
  if (Array.isArray(savedItems)) {
    state.items = savedItems.filter((item) => {
      const product = item && state.productsById.get(item.product_id);
      const quantity = Number(item?.quantity);
      return product && Number.isFinite(quantity) && quantity > 0 && (product.baseUnit !== "stuk" || Number.isInteger(quantity));
    })
      .map((item) => ({
        product_id: item.product_id,
        quantity: String(item.quantity),
        preference: item.preference === "brand" ? "brand" : "cheapest",
        brand: typeof item.brand === "string" ? item.brand : "",
      }));
  }
  const savedOverrides = readStorage(OVERRIDE_STORAGE_KEY, {});
  if (savedOverrides && typeof savedOverrides === "object" && !Array.isArray(savedOverrides)) {
    state.overrides = Object.fromEntries(Object.entries(savedOverrides).filter(([key, value]) => typeof key === "string" && typeof value === "string"));
  }
  showStorageNotice();
}

function indexSnapshot(snapshot) {
  if (!Array.isArray(snapshot.catalog) || !snapshot.retailers || typeof snapshot.retailers !== "object") {
    throw new Error("De prijssnapshot heeft een onverwacht formaat.");
  }
  state.catalog = snapshot.catalog.map((product) => ({
    ...product,
    _aliases: (product.aliases ?? []).map(normalizeText),
  }));
  state.productsById = new Map(state.catalog.map((product) => [product.id, product]));
  state.retailers = snapshot.retailers;
  for (const [retailerId, retailer] of Object.entries(state.retailers)) {
    const offers = Array.isArray(retailer.offers) ? retailer.offers.map(preparedOffer) : [];
    for (const product of state.catalog) {
      state.offersByProduct.set(`${product.id}:${retailerId}`, offers.filter((offer) => isEquivalent(product, offer)));
    }
  }
}

async function start() {
  try {
    const response = await fetch("data/snapshot.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`De prijssnapshot kon niet worden geladen (HTTP ${response.status}).`);
    const snapshot = await response.json();
    const retrievedAt = new Date(snapshot.source?.retrievedAt);
    elements.snapshotStatus.textContent = Number.isNaN(retrievedAt.getTime())
      ? "Ophaaldatum van de bron is niet beschikbaar."
      : `Bronbestand opgehaald op ${new Intl.DateTimeFormat("nl-NL", { dateStyle: "medium", timeStyle: "short" }).format(retrievedAt)}. Dit is niet de waarnemingsdatum van de prijzen.`;
    indexSnapshot(snapshot);
    loadSavedState();
    renderCatalog();
    renderShoppingList();
    elements.loading.hidden = true;
    elements.app.hidden = false;
    document.addEventListener("click", handleClick);
    document.addEventListener("input", handleInput);
    document.addEventListener("change", handleChange);
  } catch (error) {
    elements.loading.hidden = true;
    elements.error.hidden = false;
    elements.error.textContent = `${error.message} Start de webapp via een lokale HTTP-server; direct openen als bestand ondersteunt het laden van data niet.`;
  }
}

start();