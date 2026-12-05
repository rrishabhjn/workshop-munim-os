const QUERY_HONORIFICS = new Set([
  "ji",
  "sir",
  "mam",
  "maam",
  "madam",
  "bhaiya",
  "bhai",
  "shri",
  "sri",
]);

const OUTER_PUNCT_RE = /^[ \t\r\n.,;:!?"'()[\]{}]+|[ \t\r\n.,;:!?"'()[\]{}]+$/g;
const NUM_COMMA_RE = /^[\d,]+(?:\.\d+)?$/;
const PURE_NUM_RE = /^\d+(?:\.\d+)?$/;
const CONSONANT_Y_RE = /^[a-z]{2,}[^aeiou]y$/;
const IES_PLURAL_RE = /^[a-z]{3,}ies$/;
const S_PLURAL_RE = /^[a-z]{4,}[^s]s$/;

function wordVariants(tok) {
  const variants = [tok];
  if (CONSONANT_Y_RE.test(tok)) {
    variants.push(`${tok.slice(0, -1)}ies`);
  } else if (IES_PLURAL_RE.test(tok)) {
    variants.push(`${tok.slice(0, -3)}y`);
  } else if (S_PLURAL_RE.test(tok)) {
    variants.push(tok.slice(0, -1));
  }
  return variants;
}

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normalizeToken(raw) {
  let tok = String(raw || "")
    .replace(OUTER_PUNCT_RE, "")
    .toLowerCase();
  tok = tok.replace(/^[₹#]+/, "").replace(OUTER_PUNCT_RE, "");
  if (!tok) return "";
  if (NUM_COMMA_RE.test(tok) && /\d/.test(tok)) {
    tok = tok.replace(/,/g, "");
  }
  return tok;
}

export function tokenizeSearchQuery(query) {
  const parts = String(query || "")
    .trim()
    .split(/\s+/)
    .map(normalizeToken)
    .filter(Boolean);
  if (parts.length > 1) {
    const filtered = parts.filter((t) => !QUERY_HONORIFICS.has(t));
    if (filtered.length > 0) return filtered;
  }
  return parts;
}

function flattenFields(fields, out = []) {
  if (fields == null) return out;
  if (Array.isArray(fields)) {
    for (const item of fields) flattenFields(item, out);
  } else {
    const s = String(fields).trim().toLowerCase();
    if (s) out.push(s);
  }
  return out;
}

export function matchesSearchQuery(query, fields) {
  const tokens = tokenizeSearchQuery(query);
  if (!tokens.length) return true;

  const textHay = flattenFields(fields).join(" ");
  if (!textHay) return false;
  const textHayNoComma = textHay.replace(/(\d),(?=\d)/g, "$1");

  return tokens.every((tok) => {
    if (PURE_NUM_RE.test(tok)) {
      const re = new RegExp(`(?:^|\\D)${escapeRegExp(tok)}(?=\\D|$)`);
      return re.test(textHayNoComma);
    }
    return wordVariants(tok).some((v) => textHay.includes(v));
  });
}
