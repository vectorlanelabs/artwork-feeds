# Sources and licensing

Apart from `wallside.csv`, every image is served directly by the museum that holds
the work. This repository
stores only links and captions. [`data/catalog.csv`](data/catalog.csv) lists, for
every entry, the source, object ID, museum record page, image URL and pixel size.

| `source` | Institution | Images and data | Terms |
|---|---|---|---|
| `nga` | National Gallery of Art, Washington | [NGA Open Data](https://github.com/NationalGalleryOfArt/opendata); only images flagged `openaccess`, served by the NGA IIIF service | [CC0 open access](https://www.nga.gov/artworks/free-images-and-open-access) |
| `cleveland` | Cleveland Museum of Art | [Open Access API](https://openaccess-api.clevelandart.org/); only records marked `CC0` | [CC0](https://www.clevelandart.org/open-access) |
| `aic` | Art Institute of Chicago | [Public API](https://api.artic.edu/docs/) and IIIF; only `is_public_domain` works | [CC0 public domain images](https://www.artic.edu/open-access/open-access-images) |
| `met` | The Metropolitan Museum of Art, New York | [Collection API](https://metmuseum.github.io/); only `isPublicDomain` works | [CC0 Open Access](https://www.metmuseum.org/about-the-met/policies-and-documents/open-access) |
| `rijksmuseum` | Rijksmuseum, Amsterdam | [Data services](https://data.rijksmuseum.nl/); only records marked public domain | [Data policy](https://data.rijksmuseum.nl/policy/) |

`wallside.csv` links to images hosted by [Wallside](https://thewallside.com). They are
not covered by the museum terms above, and their rights have not been verified.

`images/van-gogh-sunflowers.jpg` is a copy of the public-domain reproduction of Van
Gogh's *Sunflowers* (National Gallery, London) from
[Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Vincent_Willem_van_Gogh_127.jpg).
It is stored here because the TV app cannot load images from Wikimedia.

Captions are built from each museum's title, artist and date fields. Where a museum
names no artist, the caption says "Unknown artist". A long print series name is
dropped from some titles.

The artworks are offered by these institutions as public domain or CC0. This
project is not affiliated with or endorsed by any of them. Attribution is not
required by CC0, but it is given here and in the captions.

The scripts in this repository may be used freely.

## Why there are no Wikimedia Commons images

Wikimedia's image servers answer HTTP 403 to generic library user agents. Aerial
Views downloads images with OkHttp's default agent (`okhttp/x.y.z`), so Commons
links would not display on the TV.
