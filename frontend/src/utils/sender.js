// Sender settings kept in this browser: the name the email is signed with and a short
// description of what is offered. The server cleans them again, so these rules only keep the
// request tidy. Input fields hold the raw text; cleaning happens when a request is built.

const KEY = 'salesagent_sender';
export const LIMITS = { name: 60, product: 200 };

// Same rules as the backend (sender_settings.py): one line, no control or invisible
// characters, no angle or square brackets, capped length.
export function cleanField(value, limit) {
  if (typeof value !== 'string') return '';
  let text = '';
  for (const ch of value) {
    const c = ch.codePointAt(0);
    const invisible = (c >= 0x200b && c <= 0x200f) || (c >= 0x202a && c <= 0x202e)
      || (c >= 0x2060 && c <= 0x2064) || c === 0xfeff;
    if (c < 32 || c === 127) text += ' ';
    else if (!invisible) text += ch;
  }
  return text.replace(/[<>[\]{}]/g, '').replace(/\s+/g, ' ').trim().slice(0, limit).trim();
}

export function loadSender() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(KEY) || 'null');
    if (parsed && typeof parsed === 'object') {
      return {
        name: typeof parsed.name === 'string' ? parsed.name.slice(0, LIMITS.name) : '',
        product: typeof parsed.product === 'string' ? parsed.product.slice(0, LIMITS.product) : '',
      };
    }
  } catch (_) {}
  return { name: '', product: '' };
}

export function saveSender(sender) {
  try {
    window.localStorage.setItem(KEY, JSON.stringify({ name: sender.name, product: sender.product }));
  } catch (_) {}
}

// The fields to add to the run request. Blank fields are left out so the server uses its defaults.
export function senderPayload(sender) {
  const out = {};
  const name = cleanField(sender && sender.name, LIMITS.name);
  const product = cleanField(sender && sender.product, LIMITS.product);
  if (name) out.sender_name = name;
  if (product) out.sender_product = product;
  return out;
}