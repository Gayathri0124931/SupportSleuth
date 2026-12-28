# Deploying on AWS

One EC2 server runs the same Docker Compose setup as your computer, with Caddy in front for HTTPS. This is the simplest setup that works for a demo. EC2 costs money while it runs, so stop the instance when you are not using it.

## 1. Create the server

In the EC2 console, launch an instance with:

- Amazon Linux 2023, type `t3.medium` (building the images and loading PyTorch needs about 4 GB of memory)
- 30 GB of gp3 storage
- a security group that allows ports 80 and 443 from anywhere, and port 22 from your IP address only

Give it an Elastic IP, and point a domain or subdomain at that address with an A record. HTTPS needs a domain.

## 2. Install Docker

```bash
sudo dnf install -y docker git
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user   # then sign out and in again

sudo mkdir -p /usr/local/lib/docker/cli-plugins
for plugin in compose buildx; do
  case $plugin in
    compose) url=https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 ;;
    buildx)  tag=$(curl -s https://api.github.com/repos/docker/buildx/releases/latest | grep -oP '"tag_name": "\K[^"]+')
             url=https://github.com/docker/buildx/releases/download/$tag/buildx-$tag.linux-amd64 ;;
  esac
  sudo curl -fsSL "$url" -o /usr/local/lib/docker/cli-plugins/docker-$plugin
  sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-$plugin
done
```

## 3. Start the app

```bash
git clone https://github.com/Gayathri0124931/SupportSleuth.git && cd SupportSleuth
cat > .env <<EOF
JWT_SECRET=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$(openssl rand -hex 16)
DOMAIN=support.example.com
GEMINI_API_KEY=
EOF
nano .env   # set your domain and your Gemini key
docker compose -f docker-compose.yml -f docker-compose.aws.yml up --build -d
```

Caddy gets a certificate for the domain by itself.

## Before you share the link

- The demo accounts have a public password, so anybody can sign in, including to the support page. That is fine for a demo with simulated data. Never put real data in it.
- Visitors use your Gemini quota. Each account may send 20 messages a minute. Use a free-tier key, or set a spending limit for the key's project.

## For real production use

Move PostgreSQL to RDS for backups, keep the secrets in AWS Secrets Manager, run the containers on ECS with more than one copy, and replace the in-memory rate limiter with Redis.
