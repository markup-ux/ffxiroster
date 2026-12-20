# FFXI roster log

A small site that keeps a dated log of character names published on Final Fantasy XI private-server websites.

It reads the public player pages for Eden, Gaia, Dawn, and Horizon. Each poll stores the name, job, rank, and nation those pages show, plus the time. Zones are not stored. A row means the website displayed that name. It does not show who controls the character, and it does not reconstruct play from before the log started.

The same name on two servers is two separate records. Search a name to see both.

This is a starting point. Copy it, run your own copy, and change it.

![Home page, with the four servers and the time of the last poll](screenshots/home.png)

![Search for a name, showing the record from each server](screenshots/search.png)

![Character page, with the job history each server's page showed](screenshots/character.png)

## What you need

Python 3.11 or newer. There are no extra packages.

## Run it

```bash
python app.py
```

Open http://127.0.0.1:8765

The first poll runs at startup. After that the pages are read every 10 minutes, with a short pause between requests. The database is `data/roster.sqlite`. That file is the history. Back it up. It is not part of this repository.

One poll, then exit:

```bash
python app.py --once
```

## Put it on the internet

Run the app on the machine only:

```bash
python app.py --public
```

`--public` hides the manual poll button. Leave that button off a public site. Anyone who can press it can make the app read all four servers again.

Put a web server in front of it and serve HTTPS. Example for Caddy:

```text
ffxiroster.com, www.ffxiroster.com {
    reverse_proxy 127.0.0.1:8765
}
```

Point the domain's A records at the machine. Keep the app on `127.0.0.1`.

A service file, if you use systemd:

```ini
[Service]
WorkingDirectory=/opt/ffxiroster
ExecStart=/usr/bin/python3 app.py --public
Restart=on-failure
```

## Add another server

Each server is a reader in `ffxi_directory/readers.py`. A reader returns sightings with a name, job, rank, nation, and whether the page marked the character online. Add the server to `SOURCES`. Keep zones, linkshells, and other page fields out of the stored record.

A server that only posts a player count has nothing to attach to a name.

## Tests

```bash
python -m unittest discover -s tests
```

## License

MIT. See `LICENSE`.

Not affiliated with Square Enix. Final Fantasy XI is their trademark.
