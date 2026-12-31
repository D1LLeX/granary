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

This installs Docker if it's missing, starts Granary, and prints the address to open.

**To update**, open **Settings** and press **Check for updates**. Your inventory is backed up first. Running the install command again also works.

To use another port or set a password:

```bash
curl -fsSL https://raw.githubusercontent.com/D1LLeX/granary/main/install.sh | sudo GRANARY_PORT=9000 GRANARY_PASSWORD='choose one' bash
```

## What it does

- **Check in and out by barcode.** Any USB barcode reader that acts as a keyboard works, which is most of them. There's nothing to set up.
- **Fills in calories and macros** from [Open Food Facts](https://world.openfoodfacts.org), and medicine names from [openFDA](https://open.fda.gov). Each product is looked up once, then works offline.
- **Days of food and water** for your household. The defaults are 2,000 calories for adults, 1,000 for young children, and 1 gallon of water each per day. You can change them all.
- **Tags** show what is approaching or past its best by date, approaching the end of its shelf life, or expired.
- **Expiration and rotation alerts**, set your way for everything or for a single item, for food, medicine, water, fuel, batteries and anything else that goes stale, by [Gmail](docs/gmail.md) or [ntfy](https://ntfy.sh) phone notification.
- **Use part of a package.** Take a cup of rice out of a 5 lb bag, by cups, servings, weight, gallons or rounds. Pick items from a list if there's no barcode handy.
- **Shopping list.** Set minimums for items and goals such as 90 days of food, and see what's still needed. Print it or send it to yourself.
- **Nightly backups** you can restore from the screen.
- **Same item, different dates.** Bottles that expire in 2028 and 2029 share one entry. Open it in the list to see each batch, and choose which to take from.
- **Best by date and shelf life.** Rice in Mylar with an O2 absorber outlasts its best by date by many years. Record the packaging and an approximate shelf life for each batch, and get alerts for either date, both, or neither. The shelf life is your estimate; Granary doesn't judge whether food is safe.
- **Uses up first what runs out of time first.** Checking out tells you which one to take, and from where.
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

Granary backs itself up every night, or at the next start if it was off. It keeps 14 days, plus one a month for a year. To go back to one, open **Settings**, choose it under **Backups**, and press **Restore**. Your current inventory is saved first.

Backups go in `/opt/granary/backups`. That's the same drive as Granary, so **keep a copy somewhere else too**. Two ways:

- **Save to another drive.** Run the install command with `sudo GRANARY_BACKUP_DIR=/mnt/backup/granary bash`. User ID 10001 must be able to write there. For a network share, make sure it's mounted before Granary starts.
- **Fetch copies from another machine** on a schedule. Add `-u x:yourpassword` if you set a password:
  ```bash
  curl -fsS -o "granary-$(date +%F).db" http://granary-address:8420/api/backup
  ```

Backups leave out your Gmail and ntfy sign-ins, so on a new machine you connect those again. To move Granary, install it on the new machine, put a backup file in its backup folder, and restore it from Settings.

Remove Granary. **This deletes your inventory and its local backups:**

```bash
sudo systemctl disable --now granary-update.path
sudo rm /etc/systemd/system/granary-update.*
sudo docker compose --project-directory /opt/granary down -v && sudo rm -r /opt/granary
```

## More

- [Set up Gmail alerts](docs/gmail.md)
- [Changes in each version](CHANGELOG.md)
- [Roadmap](docs/roadmap.md): Raspberry Pi kiosk, meal suggestions
- [Working on the code](CLAUDE.md)

The code is MIT licensed. The bundled Barlow and Big Shoulders fonts are under the SIL Open Font License. Food data is © Open Food Facts contributors, under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
