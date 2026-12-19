# TODO

## Shopping suggestions: what to buy to match better

Suggest a few items to buy that would make the existing wardrobe work better, based on what's already in it.

**Idea**
- Look at the wardrobe as a whole: types, colours, formality, seasons, materials and styles, plus what actually gets worn (wear history, ratings, accepted and rejected suggestions, learned preferences).
- Find the gaps:
  - items that rarely or never pair with anything ("orphans");
  - missing basics for a silhouette (e.g. lots of tops, one pair of trousers, no neutral shoes);
  - occasions from the notification schedules (work, weekdays) with thin coverage;
  - seasons or weather the wardrobe can't handle.
- Recommend a short list, roughly 3–5 items. Each should say:
  - type, colour, material and formality;
  - why it's suggested;
  - which existing items it pairs with, and how many new outfits it unlocks.
- Respect the user's favourite and avoided colours, style sliders and body measurements.

**Possible shape**
- **Backend:** a `shopping_suggestions` service. Its deterministic part scores the gaps from the vocabulary and the pairing data; a text model (`require_internal_ai("text")`) then writes the picks and the reasoning. It needs a prompt in `app/prompts/` that uses `<<TOKENS>>` vocabulary, so suggestions stay in the known types and colours.
- **Endpoint:** `GET/POST /api/v1/shopping-suggestions`, cached per user and refreshed when the wardrobe changes a lot.
- **Frontend:** a "What to buy" page or dashboard card. Each suggestion shows the existing items it completes, plus actions: "dismiss", "already have it", and "bought it", which links to adding the new item and then checks the predicted matches.
- **Nice to have:**
  - a store search link per suggestion (generic query built from type, colour and material; no affiliate links);
  - a budget or price-range setting.
- **Rules:** i18n for every string in all 8 locales; hide it when text AI is off (capabilities / `lib/ai-routes.ts`).

**Open questions**
- Should it run on demand only, or also as an occasional notification?
- How should "unlocks N outfits" be measured: a pairing simulation against the current wardrobe, or the AI's estimate?
