# Put Stitch on a server

These steps take a plain Linux server from nothing to Stitch at your own HTTPS address. Everything runs through one script, `./stitch`, from the folder you clone below.

## What you need

- **A server:** Ubuntu 24.04 or Debian 12, 2 CPUs, 4 GB of memory and 40 GB of disk. Idle, Stitch uses about 0.5 GB; building it and large datasets need the rest. More datasets or several questions at once need more.
- **A domain name** you can point at the server, such as `stitch.yourcompany.com`.
- **Open ports:** 80 and 443 to everyone, and 22 (SSH) to you. Nothing else needs to be reachable.
- **A key from one AI provider:** OpenAI, Anthropic, Gemini, Groq, xAI, Moonshot or NVIDIA. Stitch starts without one, but it can't answer questions until it has one.

You pay your host for the server and your provider for the model calls. Stitch limits model spending to $25 and 200 questions a day by default; [Spending limits](#spending-limits) says how to change that.

## Set it up

1. **Point the domain at the server.** At your domain provider, add an `A` record for the name with the server's IPv4 address. Add an `AAAA` record only if the server has a working IPv6 address. Check it from your own computer; the answer must be the server's address:

   ```bash
   nslookup stitch.yourcompany.com
   ```

2. **Open ports 80 and 443** in your host's firewall panel, if it has one.

3. **Sign in to the server and install Docker, Git and curl:**

   ```bash
   sudo apt-get update && sudo apt-get install -y git curl
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker "$USER"
   ```

   Sign out and in again so the last line takes effect. `docker compose version` must print 2.24.4 or newer.

4. **Get Stitch:**

   ```bash
   git clone https://github.com/hareeshkumarch/analytics.git stitch
   cd stitch
   ```

5. **Create the settings,** with your own domain:

   ```bash
   ./stitch setup stitch.yourcompany.com
   ```

   This writes `.env.production` with new random passwords. Copy that file to a password manager now. The backups don't contain it, and saved provider keys can't be read without its `APP_MASTER_KEY`.

6. **Add your provider key.** Open the file with `nano .env.production` and fill in one line, such as `OPENAI_API_KEY=`. You can also skip this and add the key in the app later.

7. **Start it.** The first start builds everything and takes several minutes:

   ```bash
   ./stitch start
   ```

   It refuses to start, and names the line to fix, while a required setting is missing. It gets the HTTPS certificate by itself and renews it.

8. **Create your account.** Nobody can create the first account from the internet, so do it here. It asks for a password of at least 12 characters:

   ```bash
   ./stitch owner you@yourcompany.com
   ```

9. **Open `https://stitch.yourcompany.com`,** sign in, choose **Try with sample data** and ask a question. Add other people under Settings, People.

After a reboot, Stitch starts again by itself.

## Add or change a provider key

In the app, open Settings, Providers and save the key there. It is stored encrypted.

Or put it in `.env.production` and run `./stitch start` again.

## Update to a new version

```bash
./stitch update
```

This saves a backup, fetches the newest version, applies database changes and starts it. Stitch is away for a minute or so at the end.

To go back, use the backup that the update made; its folder starts with `before-update`:

```bash
git checkout "$(cat backups/server/before-update-YYYYMMDD-HHMMSS/version)"
./stitch restore backups/server/before-update-YYYYMMDD-HHMMSS
```

Questions and changes made since that backup are lost. When you want newer versions again, run `git checkout main` and then `./stitch update`.

## Backups

Stitch saves a backup in `backups/server` every day at 02:00 UTC and keeps the last 14. Set `BACKUP_HOUR_UTC` or `BACKUP_KEEP_DAYS` in `.env.production` to change that, then run `./stitch start`. Make one yourself at any time with `./stitch backup`; those are kept until you delete them.

If a daily backup fails, `./stitch status` shows `backup` as unhealthy, `./stitch logs backup` says why, and it tries again every 15 minutes.

**Copy backups to another machine,** because these sit on the same disk as the data. From your own computer:

```bash
rsync -a you@SERVER:stitch/backups/server/ stitch-backups/
```

A backup holds the database and the data files. It does not hold `.env.production`.

## Restore

On the same server:

```bash
ls backups/server
./stitch restore backups/server/daily-YYYYMMDD-HHMMSS
```

It checks the backup, asks you to type `yes`, saves the current data first, then replaces everything. If the current data is too damaged to save, add `--skip-safety-copy`.

On a new server, follow [Set it up](#set-it-up) to step 7, but put your saved `.env.production` in place instead of running `./stitch setup`. Copy the backup folder into `backups/server`, then run the same restore command. Skip step 8, because your accounts come back with the backup.

## Everyday commands

| Command | What it does |
|---|---|
| `./stitch status` | Shows every part and whether it is healthy |
| `./stitch logs` | Follows the logs; add `api`, `worker`, `web` or `edge` for one part |
| `./stitch stop` | Stops Stitch and keeps its data |
| `./stitch start` | Starts it, or applies a change in `.env.production` |
| `./stitch password EMAIL` | Sets a new password for someone who lost theirs |
| `./stitch monitoring` | Also starts Prometheus and Grafana, reachable only from the server itself |

To see Grafana from your own computer, run `ssh -L 3001:127.0.0.1:3001 you@SERVER` and open `http://127.0.0.1:3001`. The user is `admin` and the password is `GRAFANA_ADMIN_PASSWORD` in `.env.production`.

## Spending limits

Add any of these to `.env.production`, then run `./stitch start`. The day starts at midnight in the workspace's time zone.

```bash
WORKSPACE_DAILY_RUN_LIMIT=200
WORKSPACE_DAILY_COST_LIMIT_USD=25
```

Set a limit in your provider's own console too.

## Databases people connect

On a server, Stitch refuses database hosts on private networks, so nobody can point it at its own database. Databases with a public address work as they are. To allow one on your private network, name it in `.env.production` and run `./stitch start`:

```bash
PRIVATE_DATABASE_HOSTS=db.internal.example
POSTGRES_PORTS=5432
```

Give Stitch a login that can only read. A database read live keeps its login here, encrypted with `APP_MASTER_KEY`.

## Change the master key

1. Make a new key: `head -c 32 /dev/urandom | base64 | tr '+/' '-_'`
2. In `.env.production`, put it before the old one: `APP_MASTER_KEY=new,old`
3. Run `./stitch start`, then re-encrypt the saved provider keys and database logins:

   ```bash
   docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml exec api python -m app.jobs.rotate_credentials
   ```

4. Remove the old key and its comma, and run `./stitch start` again.

Don't change `POSTGRES_PASSWORD` after the first start: the database keeps the one it was created with.

## When something is wrong

- **The address doesn't answer or shows a certificate error.** Check that `nslookup` gives this server's address and that ports 80 and 443 are open, then read `./stitch logs edge`. After several failed tries, the certificate service can make you wait an hour.
- **A part is unhealthy.** Read `./stitch logs` for that part. [`runbook.md`](runbook.md) covers each kind of failure.
- **The build stops with "Killed".** The server ran out of memory. Use one with 4 GB.
- **The disk is full.** `docker image prune` removes builds of older versions. Old `manual`, `before-update` and `before-restore` backups are yours to delete.

## Try it on your own computer first

`./stitch setup stitch.localhost` and `./stitch start` run the same setup at `https://stitch.localhost` with a test certificate, which the browser warns about. `python3 scripts/server/rehearsal.py` runs every step of this page that needs no real domain, backup and restore included. It replaces the data of the Stitch it runs on, so never run it on your real server.
