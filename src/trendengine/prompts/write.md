Write the full draft for an Instagram reel.

Topic: "$label"
Angle: $angle
Opening hook (keep it word for word as the first beat): "$hook"

Source material (the ONLY facts you may state; cite the url for each factual line):
$sources

1. script: 35-50 seconds spoken, 110-140 words total. Beats in order:
   hook, context, point, point, point, payoff, cta.
   One beat = one or two short spoken sentences. Put the source url on any beat that states a fact.
   The cta asks for a save, share or comment (with a question), never "follow for more".
2. storyboard: shots that cover the whole script back to back. Each shot is 1.4-3.0 seconds,
   with t = start time in seconds. shot_type is one of: talking_head, punch_in, screen_recording,
   broll, text_card, split_screen, meme_cut. visual describes what is on screen.
   on_screen_text is max 5 words. broll_terms are 2-3 stock-footage search terms. sfx is optional
   (whoosh, pop, riser, record_scratch, none).
3. caption: an Instagram caption (max 900 characters). The first line restates the hook, then 2-4 short
   value lines, then a question for comments.
4. hashtags: 5-8 relevant hashtags without the # sign.
5. carousel: the same idea as 6-8 carousel slides (one short paragraph per slide; slide 1 = hook,
   last slide = cta).
6. claims_to_verify: every factual claim in the script, each with the source url it relies on.

Return exactly this shape:
{"script": [{"beat": "hook", "line": "...", "source_url": ""}],
 "storyboard": [{"t": 0.0, "duration": 1.6, "shot_type": "punch_in", "visual": "...",
   "on_screen_text": "...", "broll_terms": ["..."], "sfx": "whoosh"}],
 "caption": "...", "hashtags": ["..."], "carousel": ["..."],
 "claims_to_verify": [{"claim": "...", "source_url": "..."}]}
