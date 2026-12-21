# 02 - Reference research: Ramp, Notion, ChatGPT, Rogers

Author: designer-craft. Date: 2026-11-26.

## Method and limits (read this first)
- I fetched the four home pages with WebFetch. Each returned a **text-only extraction**: no CSS, no computed styles, no screenshots. So direct fetches gave structure, navigation and copy, but **not** fonts, hex values, radii or motion. I say so per site.
- For visual specifics I fell back to web search. Most results are **third-party reconstructions** (DESIGN.md galleries, UX teardowns, community themes). They are tagged `[3rd-party]` and treated as approximate. First-party or near-first-party sources are tagged `[primary]`.
- Nothing below is invented. Where I could not verify something I say "not verified" and the plan does not depend on it.

---

## Ramp (ramp.com)

Direct fetch, https://ramp.com [primary, text only]
- Top bar: Products, Customers, Partners, Resources, Pricing, then "Sign in" plus two CTAs, "See a demo" and "Get started". One primary + one secondary action, not five.
- Hero: one headline ("Time is money. Save both.") over a single field and one button. Very low step count to the goal.
- Product shown through real screenshots (alt text "Bill-creation workflow"), not abstract illustration.
- Could not determine: fonts, colours, radii, motion.

Search [3rd-party]: https://www.shadcn.io/design/ramp , https://www.webdesignhot.com/design.md/ramp/ , https://styles.refero.design/style/b38702a0-75ab-474c-9106-00b624535825 , designer account https://pt.linkedin.com/in/henriquemeyrelles
- **Type:** Lausanne (licensed grotesk), mostly weight 400; Inter/system as fallback. Restraint comes from a single family and regular weights, not bold everywhere.
- **Palette:** near-black ink (~#212121) on white/warm canvas is the working colour; the brand yellow (~#FFE74C, sources disagree) is **reserved for CTAs**. Gradients exist but only inside product imagery, "never for buttons or page backgrounds".
- **Density:** described as "dense", "structured", "editorial".
- **Takeaway for us:** brand accent used almost only for the primary action; neutral ink does the rest; screenshots over decoration.

## Notion (notion.so -> 307 to notion.com)

Direct fetch, https://www.notion.com/ [primary, text only]
- Top bar with grouped Resources menu; one filled CTA "Try Notion"/"Get Notion free" paired with "Request a demo".
- Product mockups centre on a **left sidebar of grouped lists** ("Favorites", "Agents", "Teamspaces").
- Stacked sections: heading, one line of copy, one visual. Could not determine fonts or colours.

Search [3rd-party]: https://www.designyourway.net/blog/what-font-does-notion-use/ , https://www.shadcn.io/design/notion/raw , https://ggprompts.github.io/htmlstyleguides/styles/notion-style.html
- **Type:** Inter (or an Inter-based custom "Notion Sans") across platforms. Consistent across sources.
- **Palette:** warm off-white sidebar (~#FAFAF8 / #F6F5F4), hover as warm near-black at ~6% opacity (rgba(55,53,47,0.06)). Hover is a tint, not a border or shadow.
- **Takeaway:** sidebar as quiet, slightly tinted surface; hover = faint tint; content area white; almost no borders.

## ChatGPT (chatgpt.com)

Direct fetch, https://chatgpt.com [primary, text only]
- Nav labels "New chat", "Deep research", "Settings" grouped (likely left panel; not confirmed by the fetch).
- Empty state is a single question heading ("What are you working on?" / "Where should we begin?") above the composer. No dashboard.
- Composer placeholder "Chat with ChatGPT"; tools sit in a row inside/under the composer.
- Error state copy: "Chat stopped unexpectedly" + **Retry**. Disclaimer: "ChatGPT is AI." Short, plain.
- Could not determine fonts, colours, radii.

Search [3rd-party]:
- Citations teardown https://aiuxplayground.com/teardowns/chatgpt/citations (fetched): **inline chips sit at the end of the claim** they support; a chip opens a **popover anchored to the chip** (publisher, headline, dated snippet); "+N" chips page through sources "1/N"; a **"Sources" control under the reply opens a right-hand panel** of cards while the answer stays visible. Critiques: truncated names, short snippets, and **the sidebar does not highlight which card maps to the chip you opened**.
- OpenAI 2024 search launch (via https://www.seroundtable.com/chatgpt-search-38337.html): "Click the Sources button below the response to open a sidebar with the references."
- Layout: message column measured at ~768 px in a 1920 px window, ~716 px with sidebar open (https://www.ai-toolbox.co/ai-toolbox-chatgpt-features/make-chatgpt-chat-wider-2026). Users complain the sidebar is fixed-width and truncates titles (https://community.openai.com/t/feature-request-show-full-chat-titles-on-mouse-hover/1393671).
- **Takeaway:** ~720-768 px reading column; composer anchored at the bottom of that column; layered citations (chip -> detail -> list); fix the known gap by highlighting the active source.

## Rogers (rogers.com)

Direct fetch, https://www.rogers.com [primary, text only]
- Logo served as `rogers.svg`. Utility line "Already with Rogers?" + "Sign in". Plain, direct CTA verbs: "Shop now", "View details", "Sign up".
- Could not determine typeface, hex values, red usage or button shapes from the extraction. **Not verified** whether red is used for buttons or only logo/links.

Search and documents:
- Red: 2015 rebrand lightened the red to match the Canadian flag, Pantone 485 C (https://mobilesyrup.com/2015/03/04/rogers-undergoes-brand-refresh-with-updated-logo-colour-scheme-and-website/ , https://marketingmag.ca/media/rogers-rebrand-signals-renewed-focus-on-consumers-139380). A search snippet of the Rogers Centre logo guideline lists "Rogers Red #DA291C, RGB 218/41/28, Pantone 485C" [near-primary, sister organisation]. Other colour sites give #E4002B and #EE2722 [3rd-party, unverified]; the founder says the logo itself measures ~#EE2722.
- Typeface: the Rogers Centre guideline PDF (https://rogers-centre.ca/wp-content/uploads/2024/10/Rogers-Centre-Logo-Guidelines-ENG_0824.pdf) embeds fonts named **TedNext** (DemiBold, SemiBold). I could not read the PDF text, so I cannot confirm it is the official Rogers corporate face; no other source confirmed it. It is proprietary either way, so we do not depend on it.
- **Takeaway:** use #DA291C as the canonical brand red (Pantone 485 C equivalent, sourced) and keep the logo file at its own colour; pick an open, licence-free humanist/grotesk sans that sits comfortably beside a semibold geometric-ish wordmark.

---

## Cross-site patterns we will use

| Pattern | Source | How we apply it |
|---|---|---|
| One brand accent, reserved for the primary action and identity | Ramp (yellow on CTAs only) | Rogers red only on: logo, primary button, focus ring, active nav marker, citation pill when selected. Never on large fills or backgrounds. |
| Neutral ink does the work | Ramp (~#212121), Notion (warm near-black) | Text and secondary UI in a slightly warm grey scale. |
| Single sans family, regular weights | Ramp (Lausanne 400), Notion (Inter) | One family via next/font; 400/500/600 only. |
| Tinted quiet sidebar, hover = tint | Notion | Left rail on a warm grey-50 surface, rows hover with 5-6% ink tint. |
| Empty state = one question + composer | ChatGPT | New-chat screen: heading, case picker, composer. Nothing else. |
| ~720-768 px reading column, bottom composer | ChatGPT | 720 px column, composer pinned at the bottom of the column. |
| Layered citations: inline chip -> detail -> list, answer stays visible | ChatGPT | Numbered pill -> right source drawer (does not cover the column on desktop) -> "Sources (n)" row under each answer. |
| Highlight the active source | ChatGPT gap | Selected pill and its source card share a red active state. |
| Short honest error + Retry | ChatGPT | Our existing specific error copy, in one consistent inline alert component. |
| Real product over decoration | Ramp | No illustrations or blobs; empty states use copy and one icon. |
