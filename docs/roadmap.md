# Roadmap

## Done: 0.1
Inventory, barcode check-in and check-out, nutrition lookup, days of food and water, expiration and rotation warnings (Gmail, ntfy), labels, one-line installer.

## Done: 0.2
Nightly backups with restore, rotation schedules for any item, storage goals and a shopping list.

## Done: 0.3
Checking out part of a package, choosing from a list, and bulk items that ask how much was used.

## Done: 0.4
Best by date, packaging and approximate shelf life for each batch, with alerts you can set for each kind of date and each item. Automatic tags. Forms split into sections. Updating from Settings.

## Next: wall kiosk (0.5)
The screens are already sized for touch. Still to do:
- A script that sets up Raspberry Pi OS to start straight into Granary full screen.
- On-screen keyboard, and dimming the screen when idle.
- Trying real fixed barcode readers. One that reads 2D codes is worth having, for QR labels and medicine expiration dates. Look for "USB HID keyboard" mode and automatic (presentation) scanning.

## Later
- Your own tags, alongside the automatic ones.
- "What if" calculator: how long supplies last with more people or fewer calories.
- Stock count: scan the shelves and see what doesn't match.
- Scanning with a phone camera. Browsers only allow this over HTTPS, so it needs certificates first.
- Ammunition lookup. No free, open database covers it well, so ammo is typed in once per barcode.
- Bundled food database, so even new barcodes work with no internet.

## Meal suggestions: is it practical?
Yes, if it stays modest. The obstacle isn't finding recipes; it's knowing that "Bush's Best Original Baked Beans" is *beans*.

| Approach | Works offline | Verdict |
|---|---|---|
| Tag each product with a plain ingredient ("beans", "rice") and match against a bundled set of pantry recipes | Yes, even on a Pi | **Start here.** Predictable, and can favour food that expires soon. Open Food Facts categories can suggest most tags. |
| Online recipe service | No | Poor fit: needs internet, and shares what you have stored. |
| Local AI model (Ollama) | Yes, but too slow on a Pi | Good optional extra if there's a stronger machine at home. Quantities and food safety advice would need care. |

First step: 30 to 50 recipes built from shelf-stable food, each listing ingredients, servings, and the water and fuel it needs. If those suggestions turn out to be useful, add more.
