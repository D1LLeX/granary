<picture>
  <source media="(prefers-color-scheme: dark)" srcset="app/static/brand/logo.svg">
  <img src="brand/logo-on-light.svg" alt="Granary" height="96">
</picture>

Keep track of the food, water, medicine and ammunition you have stored. Scan things in, scan them out, and see how many days your supplies would last your household.

Granary runs on your own hardware, including a Raspberry Pi, and is built for a touchscreen on the storage room wall.

![Checking in a can of beans by barcode](docs/images/scan.png)

## Install

On a 64-bit Debian, Ubuntu, Fedora or Raspberry Pi OS machine:

```bash
curl -fsSL https://raw.githubusercontent.com/D1LLeX/granary/main/install.sh | sudo bash
```

This installs Docker if it's missing, starts Granary, and prints the address to open. **Run the same command again to update**; your inventory is kept.

To use another port or set a password:

```bash
curl -fsSL https://raw.githubusercontent.com/D1LLeX/granary/main/install.sh | sudo GRANARY_PORT=9000 GRANARY_PASSWORD='choose one' bash
```

## What it does

- **Check in and out by barcode.** Any USB barcode reader that acts as a keyboard works, which is most of them. There's nothing to set up.
- **Fills in calories and macros** from [Open Food Facts](https://world.openfoodfacts.org), and medicine names from [openFDA](https://open.fda.gov). Each product is looked up once, then works offline.
- **Days of food and water** for your household. The defaults are 2,000 calories for adults, 1,000 for young children, and 1 gallon of water each per day. You can change them all.
- **Expiration and water rotation warnings** by [Gmail](docs/gmail.md) or [ntfy](https://ntfy.sh) phone notification.
- **Uses the oldest first.** Checking out tells you which date to take, and from where.
- **Prints barcode and QR labels** for things without one, such as buckets of rice or water jugs.
- **Cases:** one barcode can count as 12 cans.
- **Hands-free cards:** print the "Check in", "Check out" and "Undo" cards from Settings and scan them to switch modes.

## Good to know

- **Ordinary barcodes don't contain the expiration date**, so you tap the month and year after scanning. Further scans of the same item keep that date. Some medicine packages have a square 2D code that does include it; with a 2D reader, Granary reads the date for you.
- Nutrition data is entered by volunteers. Check it against the label for anything you rely on. Items with missing calories are listed on the front page so your day count isn't quietly wrong.
- Medicine details are for inventory only, not medical advice.
- **Keep Granary on your home network.** It has no password unless you set one, and it uses plain HTTP. Don't open it to the internet. Docker's published ports also bypass `ufw` firewall rules.
- Only barcode numbers are sent to the lookup services. You can turn lookups off in Settings.

## Look after your data

Back up (this file also contains your Gmail and ntfy sign-ins if you've set them up, so keep it private):

```bash
sudo docker cp granary:/data/granary.db ./granary-backup.db
```

Restore:

```bash
sudo docker stop granary
sudo docker cp ./granary-backup.db granary:/data/granary.db
sudo docker run --rm -v granary_data:/data -u 0 --entrypoint chown ghcr.io/d1llex/granary:latest granary:granary /data/granary.db
sudo docker start granary
```

Remove Granary. **The `-v` deletes your inventory**; leave it off to keep the data:

```bash
cd /opt/granary && sudo docker compose down -v && sudo rm -r /opt/granary
```

## More

- [Set up Gmail warnings](docs/gmail.md)
- [Roadmap](docs/roadmap.md): Raspberry Pi kiosk, meal suggestions
- [Working on the code](CLAUDE.md)

The code is MIT licensed. The bundled Barlow and Big Shoulders fonts are under the SIL Open Font License. Food data is © Open Food Facts contributors, under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
