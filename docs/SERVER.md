# From an empty server to a working address

About half an hour. You need a server with Debian 13 (or Ubuntu 24.04), 2 GB of memory and a public
address, this repository on your computer, and `make`, `ssh` and Docker with its Compose plugin on
it. Your computer's Docker does not have to be running: it only gives the orders.

In every command, replace `192.0.2.10` with your server's IPv4 address and `example.duckdns.org`
with your own name. Commands marked **server** are typed as root in a session on the server: until
step 5 the one opened with `ssh root@192.0.2.10`. The others are typed on your computer, in the
folder of this repository.

Step 5 creates the user `nheww`, which deploys, and closes the server to root. From then on, what
needs root is done in a session of `nheww` with `su -` and **root's password: keep it**, in a
password manager for instance. There is no `sudo` for `nheww`.

**If you are ever locked out:** your provider's website has a console (also called "VNC" or "web
console") that shows the server's own screen and needs no SSH. Find it now and log in once as root,
with its password. The commands to undo each step are below, and they work there too.

## 1. Log in with a key

```sh
ls ~/.ssh/*.pub || ssh-keygen -t ed25519      # make a key if you have none; give it a passphrase
ssh-copy-id root@192.0.2.10                   # asks for root's password on the server
ssh -o PasswordAuthentication=no root@192.0.2.10 echo it works
```

You should see `it works`. **Do not go on without it.** If it says `Permission denied`, repeat
`ssh-copy-id`. If it says `Too many authentication failures`, your computer offers too many keys:
name the right one in `~/.ssh/config`, with `Host 192.0.2.10`, `IdentityFile ~/.ssh/id_ed25519` and
`IdentitiesOnly yes`, one to a line.

## 2. Updates

Copy the files of this guide, then open a session:

```sh
scp -r server root@192.0.2.10:/root/
ssh root@192.0.2.10
```

**Server:**

```sh
apt update && apt full-upgrade -y
apt install -y nftables unattended-upgrades curl
cd /root/server
install -m 644 updates.conf /etc/apt/apt.conf.d/52-host.conf
install -m 644 kernel.conf /etc/sysctl.d/99-host.conf
timedatectl set-timezone UTC
reboot
```

The connection closes. After a minute, log in again. `apt-config dump | grep Reboot-Time` shows
`"08:30"`: security updates now install themselves every day, and when one needs a reboot it
happens at 08:30 UTC. `sysctl kernel.kptr_restrict` shows `2`.

To undo: `rm /etc/apt/apt.conf.d/52-host.conf /etc/sysctl.d/99-host.conf`, then `reboot`.

## 3. Firewall

A mistake here can lock you out, so the first line takes the firewall away again after 5 minutes
unless you stop it. If it says that `undo-firewall.timer` was already loaded, nothing was changed:
the undo of an earlier try is still to come, so wait for it. **Server:**

```sh
cd /root/server
systemd-run --on-active=5min --timer-property=AccuracySec=1s --unit=undo-firewall \
  systemctl disable --now nftables &&
install -m 644 nftables.conf /etc/nftables.conf &&
install -D -m 644 nftables-stop.conf /etc/systemd/system/nftables.service.d/stop.conf &&
systemctl daemon-reload &&
nft -c -f /etc/nftables.conf && systemctl enable --now nftables && systemctl reload nftables
```

Leave that session open. In a **second terminal**, `ssh root@192.0.2.10 echo it works`.

- It works: in the first session, `systemctl stop undo-firewall.timer`. `nft list table inet host`
  shows the rules.
- It does not: wait for the 5 minutes to end and nothing is closed any more.

To undo later, as root: `systemctl disable --now nftables`. After changing `/etc/nftables.conf`, always
`systemctl reload nftables`.

The firewall also limits how many connections each address may open, and all of them together; the
file gives the numbers and why. Only SSH reaches the server itself. Ports 80 and 443 already pass, to containers only, and nothing
answers there until step 7. Any other port that a container publishes stays closed.

If your provider has a firewall of its own on its website, let TCP ports 22, 80 and 443 in there.

## 4. Docker

**Server:**

```sh
curl -fsSL https://get.docker.com | sh
docker run --rm hello-world                 # "Hello from Docker!"
ip -6 route show default                    # look for "proto ra"
```

If the last one shows `proto ra`, the server learns its IPv6 route from the network, and stops
listening once Docker is there. Keep it listening, with the name after `dev` in place of `eth0`:
`echo 'net.ipv6.conf.eth0.accept_ra = 2' > /etc/sysctl.d/99-ipv6.conf && sysctl --system`. If it
shows nothing or anything else, there is nothing to do.

## 5. The user that deploys, and SSH by key only

**Server:**

```sh
passwd                                      # a password for root: a new one, or the same again
useradd -m -s /bin/bash -G docker nheww     # it has no password, so only a key opens it
install -d -m 700 -o nheww -g nheww /home/nheww/.ssh
install -m 600 -o nheww -g nheww /root/.ssh/authorized_keys /home/nheww/.ssh/authorized_keys
```

Leave that session open. In a **second terminal**, `ssh nheww@192.0.2.10`, and in it:

```sh
docker ps                                   # a line of titles, with nothing under it
su -                                        # asks for root's password
whoami                                      # root
```

**Do not go on unless all three answer like that**: after this, `su -` is the way to be root. Then,
in the first session, with an undo after 5 minutes again. **Server:**

```sh
cd /root/server
systemd-run --on-active=5min --timer-property=AccuracySec=1s --unit=undo-ssh \
  sh -c 'rm -f /etc/ssh/sshd_config.d/1[01]-*.conf; systemctl reload ssh' &&
install -m 644 ssh-access.conf /etc/ssh/sshd_config.d/10-access.conf &&
install -m 644 ssh-keys-only.conf /etc/ssh/sshd_config.d/11-keys-only.conf &&
sshd -t && systemctl reload ssh
```

Leave both sessions open. In a **third terminal**:

```sh
ssh nheww@192.0.2.10 echo it works                                   # it works
ssh -o PubkeyAuthentication=no nheww@192.0.2.10                      # Permission denied (publickey).
ssh root@192.0.2.10                                                  # Permission denied (publickey).
```

- All as shown: in the first session, `systemctl stop undo-ssh.timer`.
- The first one fails: wait for the 5 minutes to end; root and passwords can log in again.

To undo later, for instance from the provider's console after losing the key:
`rm /etc/ssh/sshd_config.d/11-keys-only.conf && systemctl reload ssh`, as root.

## 6. The name

On <https://www.duckdns.org>, log in, add your name, and write the server's IPv4 address in
**current ip** and its IPv6 address in **ipv6**, with **update ip** after each. Leave IPv6 empty
if the server has none: a wrong one stops the certificate from being issued. Then, on your computer:

```sh
getent ahosts example.duckdns.org           # on a Mac: host example.duckdns.org
```

It must show the server's addresses and no others. A change takes up to a few minutes.

## 7. nheww

```sh
cp .env.example .env.prod
chmod 600 .env.prod
```

Fill in three lines of `.env.prod`. It stays on your computer, and git ignores it.

```sh
DEEPSEEK_API_KEY=...                        # from https://platform.deepseek.com
NHEWW_ADDRESS=example.duckdns.org
SERVER=nheww@192.0.2.10
```

Then:

```sh
make deploy
make prod-login NAME=Ana                    # once for each person; asks for a password
```

The first deployment takes a few minutes and ends with two lines that say `Up`, one of them
`(healthy)`. Open `https://example.duckdns.org` and log in. The first certificate can take a minute.

If the page does not open, `make prod-logs` says why. Look for lines of `proxy-1` with `error`:

| It says | Then |
|---|---|
| `no valid A records`, `NXDOMAIN` | the name does not lead to the server yet: step 6 |
| `Timeout during connect` | a firewall is in the way (the provider's?), or the IPv6 address is wrong |
| `too many certificates` | five were issued for this name this week: wait for the time it gives |

Caddy goes on trying by itself, so there is nothing to restart.

## 8. Copies on Google Drive

Every night at 03:00 nheww copies its database on the server's own disk. This step sends that copy to
your Google Drive too, so that losing the server does not lose the lançamentos, the messages and what
nheww read in each file. **The pictures and documents themselves do not go there**: they are lost with the server,
unless you bring them to your computer now and then ("A copy on this computer", below). The
copies are encrypted on the server, which cannot open them: **only the recovery key can, and you get
it in this step, once.** nheww reaches only the files it made itself, not the rest of your Drive.

In the browser, logged in with the Google account whose Drive will have the copies, at
<https://console.cloud.google.com>. Google moves these pages now and then; the names in bold are what
to look for.

1. Create a project: any name, for instance `nheww`. Choose **Personal** when it asks who will use it
   (only you: it needs no verification by Google, and the access does not expire after seven days).
2. **APIs & Services → Library**: search for **Google Drive API** and press **Enable**.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**, of the type
   **Desktop app**. It shows a client ID and a client secret.

Put both in `.env.prod`:

```sh
NHEWW_GOOGLE_CLIENT_ID=...
NHEWW_GOOGLE_CLIENT_SECRET=...
```

Then, with a password manager open, or pen and paper:

```sh
make deploy
make backup-setup
```

- It shows the recovery key. Keep it **away from the server and from this Google account**, and where
  the others in the casa can find it. It then asks for two pieces of it. **Without the key every
  copy is worthless, and nobody can make it again.**
- It shows an address. Open it in a browser of any computer, choose the account and allow the access.
- The browser ends at a page that does not open, at `http://127.0.0.1:47811/...`. That is right. Copy
  the whole address of that page and paste it in the terminal.

It makes the first copy at once and ends with `Done`. On your Drive there is now a folder "nheww" with
eight letters and digits, the name of your key, and in it one file for each night. Do not change them; nheww
deletes what is older than 30 days by itself.
The folder of a key you replaced stays there, empty in the end: delete it yourself if you like.

**Try it once**, now that there is little to lose: `make restore` (below), with your key, choosing the
newest copy.

If a night fails, nheww says so in the conversa, with what to do. If the access was withdrawn or was
not used for six months, `make backup-setup` again: the key stays the same.

## If the server is lost, or the data has to go back

On a new server, do steps 1 to 7 first, without creating logins. `.env.prod` needs the two Google
lines of step 8, but do not run `make backup-setup`. Then, on a new server or the same one:

```sh
make restore
```

It asks for the recovery key and, on a new server, for the approval of step 8. It shows the copies
there are, gets the one you choose and checks it. If nheww is in use, it says what the copy has and
what there is now, and goes on only if you type `restore`. A wrong key or a damaged copy changes
nothing. nheww is stopped only for the last moment.

- **Pictures and documents** are not in the copies on Google Drive. Those that are still on the server stay; it
  says how many are not, and in the app each says that it is no longer there. Everything else comes back.
- **Passwords and devices are those of the copy.** A device disconnected since then is logged in
  again: look at the list in "Sua conta".
- **What was there before** is kept in `/data/before-restore-...` for 30 days, or until you delete it:
  `ssh nheww@192.0.2.10 "docker exec nheww-prod-nheww-1 sh -c 'rm -r /data/before-restore-*'"`.
- **From this computer**, without Google and with the pictures and documents: `make restore FROM=backups`. With
  `FROM=` one file, only the database.

A copy made before nheww began again (next section) is refused, before anything is replaced.

## Beginning again with an empty nheww

The version of nheww with the new schema (December 2026) starts empty: lançamentos, messages, logins, devices and
files of before are not carried over. It refuses to start on the old database and leaves it as it is. These
steps put the old data aside, where it stays until you delete it yourself. They are the same for whoever wants to
begin again later. The recovery key and the approval of Google Drive stay as they are.

1. **While the old version still runs**, bring a last copy to this computer, with the pictures and documents, and
   put that folder where the next copies do not mix with it:

   ```sh
   make backup-pull
   mv backups ../nheww-copies-of-before
   ```

2. **Tell the others** to open the app once with internet, so that what waits there to be sent goes. What is
   still waiting on a phone when nheww begins again is lost.
3. **Stop nheww and put the old data aside**, on the server:

   ```sh
   make prod-stop
   DOCKER_HOST=ssh://nheww@192.0.2.10 docker run --rm -v nheww-prod_data:/data alpine sh -c \
     'cd /data && mkdir of-before && for one in nheww.db* files backups before-restore-*; do
        if [ -e "$one" ]; then mv "$one" of-before/ || exit 1; fi; done; ls . of-before'
   ```

   The list at the end shows `nheww.db`, `files` and `backups` in `of-before`, and outside it only
   `backup-key.txt` and `google-drive.json`, if step 8 was done, and perhaps an empty folder. If it says that `of-before` exists, it was done
   already: give the new one another name, but none that begins with `before-restore-`, which nheww deletes
   after 30 days.
4. **Start the new version**, and create the logins again, one for each person:

   ```sh
   make deploy
   make prod-login NAME=Ana
   ```

5. **On each phone**, as [INSTALAR.md](INSTALAR.md) tells it ("Quando o nheww recomeça do zero"): open the app, which
   changes version by itself and asks for the login; turn the notifications on; on an iPhone, create a new
   code and put it in the atalho. Whoever does not have the app installs it.
6. **Check the copies:** `make backup` makes one now. If it complains about Google Drive, `make backup-setup`.

The old copies on Google Drive are in the same folder as the new ones, and go when they are 30 days old, like any
other. To keep them, give that folder another name on Drive before step 4, one that does not begin with "nheww ";
nheww then makes a new one.

**To go back** to the version of before: `make prod-stop`, move what the new one made into another folder and the contents of
`of-before` back to `/data`, in the same way as in step 3, and `make deploy` from the commit that ran until then.

**Only when nobody wants the old data any more**, delete it for good:
`ssh nheww@192.0.2.10 "docker run --rm -v nheww-prod_data:/data alpine rm -r /data/of-before"`.

## A copy on this computer

```sh
make backup-pull
```

It makes a copy at that moment and puts it in `backups/`, encrypted like the others:
`nheww-2026-12-02_0300.db.gz.age` is the database, and each `receipt-....age` a picture or document. Those that
are here already do not come again. Nothing here is deleted by itself. This is the only copy of the
pictures and documents away from the server.

## Opening a copy without nheww

The files are in the [age](https://age-encryption.org) format, and any program that knows it opens
them. Copies on Drive can be downloaded with the browser; those have no `receipt-....age`. Install age (`apt install age`,
`brew install age`), and write the recovery key, the whole `AGE-SECRET-KEY-1...` on one line without
spaces, in a file `key.txt`. Then:

```sh
age -d -i key.txt nheww-2026-12-02_0300.db.gz.age | gunzip > nheww.db      # a SQLite database
for f in receipt-*.age; do age -d -i key.txt "$f" > "${f%.age}"; done      # pictures and documents
rm key.txt
```

age may warn about quantum computers: the copy opens all the same. `sha256sum` of a picture or document gives the name it has in the database, in the table `attachments`.

## If the recovery key is lost

`make backup-new-key` makes another one, for the copies from now on. Do it as soon as you notice: the
copies made until then cannot be opened any more, by anybody.

## Afterwards

- **A new version:** `make deploy`. If it stops with `An earlier version of nheww made this database`:
  "Beginning again with an empty nheww", above. **Another address:** change `NHEWW_ADDRESS`, `make deploy`.
- **Docker itself** is not among the automatic updates. Now and then, `ssh nheww@192.0.2.10`,
  `su -` with root's password, and `apt update && apt full-upgrade -y`. nheww is away for a few
  seconds.
- **Anything else that needs root** (the firewall, SSH, installing something) goes the same way, or
  through the provider's console. A changed file of `server/` gets there with
  `scp -r server nheww@192.0.2.10:`, and is then in `/home/nheww/server`.
- **After a crash or a reboot** everything comes back by itself. If you stop a container by hand
  with `docker stop` or `docker kill`, it stays stopped until the next `make deploy` or reboot.

## If someone floods it

nheww goes on working for whoever is logged in while strangers send it more than they should; what
it withstands, and what it does not, is in [DESIGN.md](DESIGN.md) ("Under a flood"). What was
recorded is safe either way. If the app does not connect, or a new device is told "O nheww está muito
ocupado agora" for more than a few minutes, on your computer:

```sh
make prod-status      # both "Up", nheww "(healthy)": the program is well, and it is the way there that is full
make prod-logs        # only a sample of what is refused is written down
```

Then `ssh nheww@192.0.2.10`, `su -`, and:

```sh
grep -c 'ESTABLISHED.*dport=443 ' /proc/net/nf_conntrack       # connections now; 4000 is the most
grep 'ESTABLISHED.*dport=443 ' /proc/net/nf_conntrack | sed 's/ dst=.*//; s/.*src=//' | sort | uniq -c | sort -rn | head
```

The second one says who has the most of them. 64 is as many as one address can have.

- **A few addresses, or one network:** shut them out until the next reload or reboot. Check first
  that it is not your own (`echo $SSH_CONNECTION` starts with it).
  `nft insert rule inet host forward ip saddr 198.51.100.0/24 drop`, or
  `ip6 saddr 2001:db8::/32 drop`. `systemctl reload nftables` lets them in again.
- **Hundreds of them:** wait. Messages written meanwhile stay on the device and go out by themselves.
  Do not restart or deploy: whoever is connected stays connected, and would have to get in again.
- **Not even SSH answers:** the line to the server is full, and nothing on the server can help. Open
  the provider's console, which does not need that line, to see that the server is well, and ask the
  provider's support to filter the attack: that is done in their network.
- **For days on end:** `make prod-stop` closes nheww and keeps the data. A new name (step 6, then
  `NHEWW_ADDRESS` and `make deploy`) helps only if the server's address changes too, which the
  provider can do.

After an attack there is nothing to put back.
