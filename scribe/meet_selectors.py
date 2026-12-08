"""Every Meet page selector and phrase, in one place. When a Meet update breaks joining or captions, this is the file to
change. Read page text with textContent or inner_text only, never innerHTML."""

# Pre-join and sign-in
GUEST_NAME_INPUT = 'input[aria-label="Your name"], input[placeholder="Your name"]'   # only shown when nobody is signed in
JOIN_BUTTONS = ['button:has-text("Ask to join")', 'button:has-text("Join now")']
MIC_ON = '[aria-label^="Turn off microphone"]'
CAM_ON = '[aria-label^="Turn off camera"]'

# In the call
LEAVE_BUTTON = '[aria-label="Leave call"]'
PEOPLE_BUTTON = '[aria-label^="People"], [aria-label^="Show everyone"]'   # the older layouts; the newer one is found by its text
CAPTIONS_MENU_BUTTON = 'button[aria-label="Captions and translation"]'      # opens a small dialog
CAPTIONS_ON_BUTTON = 'button[aria-label="Turn on captions"]'                # inside that dialog
CAPTION_REGION = '[role="region"][aria-label*="aptions"]'
CHAT_BUTTON = '[aria-label^="Chat with everyone"]'
CHAT_INPUT = 'textarea[aria-label="Send a message"]'
CHAT_SEND = 'button[aria-label="Send a message"]'
CHAT_LIST = '[data-chat-list], aside[aria-label="Side panel"]'

# Page phrases, lower case (matched against the text the page shows, not hidden text)
WAITING_PHRASES = ["asking to be let in", "someone will let you in", "waiting for the host"]
DENIED_PHRASES = ["denied your request", "you can't join this video call", "no one responded to your request",
                  "removed from the meeting"]
BLOCKED_PHRASES = ["verify it's you", "verify it’s you", "unusual activity", "couldn't sign you in",
                   "this browser or app may not be secure", "confirm you're not a robot"]
ENDED_PHRASES = ["you left the meeting", "the meeting has ended", "return to home screen", "call ended"]

# Run in the page. Each returns plain strings read with textContent.
# The bot's own name on the pre-join page: the text leaf inside the tile's own wrapper (it carries a data-promo-anchor-id
# attribute), right before the tile's "more_vert" / "More options" button. Half-drawn pages show other text there first.
SELF_NAME_JS = """() => {
  const leaves = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && (e.textContent || '').trim());
  let name = '';
  for (let i = 1; i < leaves.length - 1; i++) {
    const el = leaves[i - 1], t = el.textContent.trim();
    if (leaves[i].textContent.trim() === 'more_vert' && /More options/.test(leaves[i + 1].textContent) &&
        el.closest('[data-promo-anchor-id]') && !/^Switch account$|@/.test(t)) name = t;
  }
  return name; }"""

PEOPLE_COUNT_JS = """(sel) => {
  const b = document.querySelector(sel);
  const m0 = b && ((b.textContent || '') + ' ' + (b.getAttribute('aria-label') || '')).match(/\\d+/);
  if (m0) return parseInt(m0[0], 10);
  // the current layout: a small control whose text is "People" followed by the number
  let best = null;
  for (const e of document.querySelectorAll('div,button,span')) {
    const m = (e.textContent || '').trim().match(/^People\\s*(\\d+)$/);
    if (m && (!best || e.textContent.length < best[0].length)) best = [e.textContent, parseInt(m[1], 10)];
  }
  return best ? best[1] : -1; }"""

# Caption blocks: an avatar picture plus at least two text leaves (the name first, then the words).
CAPTIONS_JS = """(sel) => {
  const region = document.querySelector(sel); if (!region) return [];
  const leaves = (el) => [...el.querySelectorAll('*')].filter(e => e.children.length === 0 && (e.textContent || '').trim());
  const out = [];
  for (const img of region.querySelectorAll('img')) {
    let block = img.parentElement;
    for (let i = 0; i < 4 && block && block !== region && leaves(block).length < 2; i++) block = block.parentElement;
    if (!block || block === region) continue;
    const t = leaves(block).map(e => e.textContent.trim());
    out.push([t[0], t.slice(1).join(' ')]);
  }
  return out; }"""

PAGE_TEXT_JS = """() => (document.body && document.body.innerText || '').toLowerCase()"""
