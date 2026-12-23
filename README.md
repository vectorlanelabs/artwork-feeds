# artwork-feeds

Free, ad-free, public-domain artwork feeds for the
[Aerial Views](https://github.com/theothernt/AerialViews) Android TV screensaver,
turning a television into a digital art display.

Christian religious art and obvious nudity are deliberately left out of the
museum feeds. The Wallside feed is screened less carefully (see below).

## Feeds

Give Aerial Views the `entries.json` link: it shows each work's title and artist. The
matching `.csv` files hold the same lists, but Aerial Views does not display their captions.

| Feed | Works | URL |
|---|---|---|
| Everything, deduplicated | 884 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/mixed/entries.json` |
| Classical landscapes (1500–1900) | 200 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/landscapes/entries.json` |
| Impressionism and its circle | 197 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/impressionism/entries.json` |
| Notable paintings across movements | 174 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/masterpieces/entries.json` |
| Seascapes and ships | 126 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/seascapes/entries.json` |
| Rijksmuseum, Amsterdam | 193 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/rijksmuseum/entries.json` |
| Van Gogh | 55 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/vangogh/entries.json` |
| Japanese paintings and prints | 99 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/japanese/entries.json` |
| Winter and snow | 43 | `https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/winter/entries.json` |

### Wallside feed (not part of `mixed.csv`)

`https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/wallside/entries.json` has 364 works
collected from [Wallside](https://thewallside.com). It differs from the feeds above:

- The images are on Wallside's servers, not a museum's, and may stop loading.
- Only titles were screened; the pictures have not been looked at.
- Public-domain status has not been checked work by work.

Collect it again with `python3 scripts/wallside.py --help` for the options.

## Set up Aerial Views

Use Aerial Views **1.8.6 or newer**. Older versions cannot read the quoted Art
Institute of Chicago links and silently skip those works.

1. Open Aerial Views settings, then **Sources → Custom feeds**.
2. Turn on **Use custom feeds**.
3. Select **Feed URLs** and enter one URL from the table. To use several, separate
   them with commas. The Everything feed already contains all the museum feeds, so there is
   no need to add those alongside it.
4. Wait for the "Validation successful" message with the photo count.

Recommended for paintings, under the appearance settings:

- **Landscape Photo scaling: Fit.** The app's default crops the image to fill the
  screen, which cuts off parts of a painting. With Fit, the background blur fills
  the empty space.
- Captions come from the **Description** metadata field, which the default photo
  overlay includes.

## Limitations

- **Winter has 43 works, not 100.** These are the snow and winter paintings that
  passed the filters and review in the first four sources.
- **Resolution varies.** Only some images are 3840 pixels wide or more. Art
  Institute of Chicago images are limited to 1686 pixels wide.
- **Shapes vary.** Images are roughly landscape but not 16:9, so expect side or
  top margins with Fit.
- **Some edges show.** Japanese prints keep their paper margins, and some museum
  photographs have a thin dark edge around the canvas.
- **Obvious nudity has been removed by hand.** Small or partly draped figures
  remain in a few paintings.
- Images stay on the museums' servers. A museum could move or block them.
- The Met's API began refusing requests partway through sourcing, so fewer of its
  works were considered than planned.

## Manage the feeds with the app (macOS)

Set it up once (needs Apple's Command Line Tools):

```bash
python3 scripts/app.py --install
```

Then open **Artwork Feeds** from `~/Applications` or Spotlight. It lists every feed
with its link. Star a work to add it to favorites, or use the bin button to remove
it from every feed. **Add More from Museums** refills a feed that has had works
removed; new ones are outlined in green. They are published straight away, so look
through them. To make your own feed, search, then press **Save Results as Feed**;
right-click one of your feeds to delete it. Changes are committed and pushed a few seconds after you make them,
and **Undo Last Change** reverses the latest one. Double-click a picture to see it
full size.

If you move this folder, or change the app's code, run the install command again.

The commands below do the same jobs without the app.

## Removing works you don't want

```bash
python3 scripts/review.py
```

This opens a local page of thumbnails. Click the ones to remove, press **Copy
command**, and run it. It removes those works from every feed and records them in
`scripts/exclude.txt`. Then commit and push. GitHub may cache the old file for
about five minutes, and Aerial Views may need its media cache refreshed.

## Your own favorites

```bash
python3 scripts/favorites.py
```

Click the works you love, press **Copy command** and run it. That writes
`favorites.csv`. Open the Artwork Feeds app (which publishes the TV copy), then add:
`https://raw.githubusercontent.com/vectorlanelabs/artwork-feeds/main/tv/favorites/entries.json`

## Regenerating

Requires Python 3 and Pillow (`pip install -r requirements.txt`).

```bash
python3 scripts/fetch.py     # gather candidates from the museum APIs (cached in .cache/)
python3 scripts/build.py     # filter, probe images, write the CSVs
python3 scripts/validate.py  # download and decode every image
```

`build.py seascapes` (or another feed name) rebuilds just that feed and adds to
`mixed.csv`, leaving the others as they are.

A rebuild fills each feed back up to its target, so review any new entries. A
fresh fetch can also give different results, because museum data changes.

## Feed format

`url,description` header, then one work per line, description quoted. This matches
Aerial Views' CSV parser: it accepts a line only if the URL path ends in a
supported image extension, and shows the description as the caption.

Licensing and attribution: see [SOURCES.md](SOURCES.md).
