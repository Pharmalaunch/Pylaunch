# PharmaLayout — how to use it

You give it an Equipment Matrix spreadsheet. It gives you a conceptual facility
floor plan. You do not need to know anything about programming.

## Start it

**On a Mac** — double-click **`Start PharmaLayout (Mac).command`**

**On Windows** — double-click **`Start PharmaLayout (Windows).bat`**

A black window opens and stays open. Ignore it — that is the program running.
Your web browser opens a page called PharmaLayout.

> **The very first time on a Mac**, macOS may refuse to open a downloaded
> script. Right-click the file, choose **Open**, then confirm. It only asks
> once.
>
> **The very first time on either**, it spends a couple of minutes setting
> itself up. After that it starts in a second or two.

## Use it

1. Drag your Equipment Matrix onto the page — or click the box and pick it.
2. Wait a few seconds.
3. The floor plan appears, with the full run report underneath it.

Your drawing is saved in **Documents → PharmaLayout**, in a folder named after
the spreadsheet you gave it. The links on the page download the same files.

## Stop it

Close the browser tab, then close the black window. Nothing keeps running.

## What the page tells you

- **A green box** — it worked. It says how many rooms, rows and corridors.
- **A red box** — something went wrong, in plain English, with what to do next.
- **Items needing a reviewer's confirmation** — not errors. The generator is
  saying it had to assume something the spreadsheet did not state, and a person
  should confirm it. They are listed at the end of the run report.
- **The full run report** — everything the program checked, and everything it
  assumed. Nothing is hidden from you.

## Questions people ask

**Does my spreadsheet get uploaded anywhere?** No. The program runs on your own
computer and the page is served from your own computer. Nothing is sent
anywhere, and it works with the internet switched off.

**Will two people get the same drawing from the same spreadsheet?** Yes,
exactly the same, down to the last byte — on either operating system, today or
next year.

**Can I change how it looks?** Yes, all of it — colours, type sizes, spacing,
the rules it follows. That part does need someone comfortable with a text
editor; point them at `README.md`.

**Something is wrong with the drawing.** The run report names every assumption
the generator made and every check it ran. Send that report along with the
spreadsheet — together they are enough to reproduce exactly what you saw.

---

If you are comfortable in a terminal, everything above is also
`pharmalayout app`, and the page is optional: see `README.md` for the command
line, which has more options.
