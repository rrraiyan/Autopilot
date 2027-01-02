# Fix scenes, with free and paid AIs

Every step of the work runs on free AIs by default. A person can choose a paid AI for any step on the dashboard's **AIs** page,
and the free one takes over again when the paid one fails. Each person's work runs on their own keys, and every AI call is
logged with what it cost.

## Fix scenes (explainers)

The free video is always made first, exactly as before, and nothing changes unless someone steps in. On the finished video's
page, **Fix scenes** lists every scene that shows a picture, with its time and the line said over it. For each one:

- **Good** marks it as checked, so the ones left to look at stand out. It is only a mark; approving the video is separate.
- **Find another one** (free): another picture or clip for the same line, or for words the person types. The picture judge
  checks it, and pictures already in the video or already turned down are left out.
- **Use my own** (free): a picture, or a clip at least as long as the scene. Its sound is not used.
- **Describe a change** (free): a small change to the picture that is there, such as "make the car red", "remove the white
  car" or "make it night". With a paid picture AI connected, each scene has the choice between the free AI and the paid one.
- **Make it move** (paid, only with the key set up): see below. The total of everything paid is repeated on a confirm page
  before anything is paid; free changes start at once.

Only the chosen scenes change. The long video is rendered again from the same narration, captions and music; a scene whose
swap or change fails keeps its picture and says why. The picture credits in the description follow the version in use. The original
stays stored, so **Use the original video** undoes it.

What can't be changed on its own: the words and the voice (voice and music are one recording and every scene is timed to it),
scenes drawn from facts (maps, charts), and the Reels and Shorts, which keep their own pictures. A scene that is a clip can be
swapped for another clip, but a change described for it is made to its first frame: the scene becomes a still picture with a slow
camera move, which a paid video AI can then make move. Changing something inside a clip while it moves is not possible here.

How a free swap is made: src/autopilot/swap.py. The dashboard side: dashboard/src/improve.ts and credits.ts.

How a free change is made (`FreeEditor` in src/autopilot/improve.py), with FLUX.2 klein 4B on Cloudflare Workers AI:

1. The vision AI reads the picture and the request, refuses what must not be made (a real person's face, false words, signs or
   logos), writes the instruction, and marks the part of the picture that changes.
2. Only that part, with some room around it, is drawn again and put back with a soft edge. Everything outside it is the picture
   as it was. A change to most of the picture, such as day to night, is drawn as a whole new picture.
3. The vision AI compares the result with the original. A change it turns down is tried twice more with corrected words; after
   that the scene keeps its picture.

It uses the keys that already draw the missing pictures (`CLOUDFLARE_ACCOUNT_ID_<NAME>`, `CLOUDFLARE_AI_TOKEN_<NAME>`) and the
usual free vision AI, whatever is picked on the AIs page, and never falls to a paid one. Cloudflare's free plan gives 10,000
units a day, shared with the other AI pictures and starting again at 00:00 UTC; a try takes about 125 to 260 of them
([prices](https://developers.cloudflare.com/workers-ai/platform/pricing/)). When they are used up, the scene says so and keeps its picture.

How each paid shot is made (src/autopilot/videoshots.py, src/autopilot/improve.py):

1. The first frame is the picture as the video shows it, cropped and framed to 16:9.
2. A director looks at the frame, the line, the shot's role and the shots either side, and writes one motion and one camera move
   that the picture's depth allows. It can keep a picture still when it would animate badly, which costs nothing.
3. The clip is made and checked: too short or a black frame is refused.
4. A judge compares frames across the clip with the first frame on fixed checks (identity kept, nothing added, no warping,
   visible motion, matches the line). A failed clip gets one retry with the judge's corrected prompt; then the picture stays.
5. Picture changes are refused when they would alter a real person's face or put false words or logos into a real photo.

Every paid job is kept by what decides its result (the frame, the length, the prompt, the try), so a rerun or a crash never
pays twice. Prices quoted before a job are logged as estimates.

What a free run saves for this (src/autopilot/rebuild.py): `improve/` beside the package, with the narration, the word timing,
the shots and their files, the on-screen text and a small picture per shot. The engine uploads it as `improve.tar` and
`improve/thumbs/`. Nothing about the free video itself changes.

Keys: a video AI (Higgsfield, `HIGGSFIELD_API_KEY_<NAME>`) for moving shots, and a picture AI (OpenAI `OPENAI_API_KEY_<NAME>`
or fal.ai `FAL_KEY_<NAME>`) for paid changes. The file store (S3_*) must be set in GitHub and on the
dashboard. With the dashboard's GitHub connection a fix starts at once; without it, at the cloud's next timed check. Locally: `python -m autopilot.improve --kit out/<video>/improve --asks asks.json --out out/improved`.

Not yet checked against the paid services themselves: the code is tested against stand-ins of their APIs. Before relying on
it, make one video, improve two or three shots, and watch the result.

## Shows: on hold, and why

Shows are drawn by code: the characters (src/autopilot/sitcom/rig.py) are the same in every frame, and their mouths follow
the recorded voices. That consistency is what makes a series watchable, and today's video AIs can't keep it:

- They redraw a character a little differently in every clip, so mixing AI clips with the drawn ones shows two styles side by
  side, which viewers notice at once.
- They can't move lips in time with recorded Bangla voices well enough.

So shows keep their current animation. A finished episode has its own **Fix scenes** page instead, free of charge: say what should
change in a scene, have a line said again or reworded, and send it all together. An AI turns the words into what the drawing code
can do (src/autopilot/sitcom/rescene.py) and the page says what it did and what was not possible. Scenes and lines that were not
asked for come out the same, Shorts of unchanged scenes keep their approval, and the version before can be brought back. Every step
on the episode's page has its own Redo too. The whole video is drawn again each time, from the same script and recordings.

When paid credits are available, the plan is two settings, never a mix:

1. **Drawn by code** (today's look).
2. **Fully made by a paid studio model**, with Claude writing every shot's prompt from the script and the cast's reference
   pictures, and judging every shot for consistency before the episode is put together.

That second setting needs a paid test on one scene first, compared side by side with today's animation. Nothing in the shows
pipeline was changed for this.
