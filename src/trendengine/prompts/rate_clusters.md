Below are topic clusters detected today across YouTube, Reddit and Google Trends. Each cluster lists the platform items that belong to it.

Rate every cluster for our Instagram account and audience.

$clusters

For each cluster return:
- index: the cluster number shown above
- label: a clean, specific topic name (max 8 words), e.g. "AI agents replacing junior analyst roles"
- search_term: a 2-4 word Google Trends search term for this topic
- niche_fit: 0-10, how well it fits our audience (AI + careers, jobs, skills, hiring, pay, workplace)
- format_fit: 0-10, how well it can be explained visually in a 30-45 second reel
- emotion: 0-10 for each of fear (job security), money, status, curiosity, controversy
- reject: true if it is off-niche, NSFW, pure news with nothing for the audience to act on, or in the "never" list
- reason: one short sentence explaining the rating

Return exactly this shape:
{"ratings": [{"index": 0, "label": "...", "search_term": "...", "niche_fit": 8, "format_fit": 7,
  "emotion": {"fear": 7, "money": 5, "status": 3, "curiosity": 8, "controversy": 6},
  "reject": false, "reason": "..."}]}
