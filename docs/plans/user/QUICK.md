# Quick start

## Ubuntu

### Initialize the machine
0. Install Required packages
```sh
sudo apt-get update
sudo apt-get -y upgrade
sudo apt-get install -y docker.io docker-compose-v2 caddy rsync docker-buildx runc
```

2. start the docker service and set permission
```sh
sudo systemctl enable --now docker
sudo usermod -aG docker ubuntu
```


### Run it
1. Clone the repo
```sh
git clone https://github.com/ramat84/htzshop

```

2. Build the app
```sh
docker compose build
```

3. Serve the app
```sh
docker compose up
```
