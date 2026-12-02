# Elastic Scaling and Load Balancing on Kubernetes

This is my final project for the Introduction to Cloud Computing course at NUIST. Our teacher gave us a list of possible topics, like analyzing a cloud provider, cloud security or a report on serverless computing. Most of them were research reports, but I picked "Experimental Study of Elastic Scaling and Load Balancing in Cloud Computing" because it was the one where I could actually build something and measure the results myself. I wanted to see how much autoscaling really helps when the load on a service changes, instead of only reading about it.

I wrote a simple web service in Python (FastAPI) that does some CPU heavy work on every request, put it in a Docker image and deployed it on a local Kubernetes cluster with minikube. Then I used Locust to send a load that goes up and down (5, 20, 40 and then 10 users) and compared three setups:

* A: 1 pod, no autoscaling
* B: Horizontal Pod Autoscaler (HPA) between 1 and 6 pods
* C: 6 pods all the time

While each test was running, a small script saved the number of pods, the HPA decisions and the CPU usage every 5 seconds. All the raw data is in the `results` folder.

Tools: Python, FastAPI, Docker, Kubernetes (minikube), HPA, metrics-server, Locust, pandas, matplotlib

## Results

| | A: 1 pod | B: HPA (1 to 6) | C: 6 pods |
|---|---:|---:|---:|
| Requests served | 9,327 | 16,196 | 16,513 |
| Throughput at peak (req/s) | 17.8 | 48.7 | 48.9 |
| Avg response time at peak (ms) | 1,468 | 64 | 63 |
| p95 response time, whole run (ms) | 1,700 | 210 | 130 |
| Pod minutes (cost) | 10.9 | 45.3 | 65.1 |

What I got from it:

* One pod can't go above about 18 requests per second because its CPU is limited to 250m. Under high load users had to wait about 1.5 s per request.
* With the HPA the cluster went up to 6 pods and handled almost exactly the same traffic as 6 fixed pods, but with about 30% fewer pod minutes.
* The autoscaler is not instant. It scaled up about 54 s after the load increased, mainly because metrics-server only updated the CPU values about once a minute. Scaling down started 145 s after the load dropped.
* The HPA decisions matched the formula from the Kubernetes docs, `desired = ceil(current * utilization / target)`, except when the scaling policy limited them (it wanted 6 pods once but could only add 2 at a time, so it went to 5).
* After the three main runs I added memory to the recording script and did one shorter extra run with 6 pods (`results/memory_check`). Memory stayed around 35 to 38 MiB per pod the whole time while CPU went from 18m to 629m, so CPU was the right thing to scale on.

## Setup

![Architecture](docs/architecture.png)

Each pod requests 100m CPU with a 250m limit. A NodePort Service spreads the connections over the pods. The HPA targets 60% CPU, can add 2 pods every 15 s and remove 1 pod every 30 s after a 60 s stabilization window (I shortened it from the default 300 s so the scale down would happen during the test).

## Charts

| Response time | Throughput |
|---|---|
| ![Response time](results/figures/fig1_response_time.png) | ![Throughput](results/figures/fig2_throughput.png) |

| Number of pods | CPU usage |
|---|---|
| ![Pods](results/figures/fig3_replicas.png) | ![CPU](results/figures/fig4_cpu.png) |

HPA events from my terminal during run B:

![HPA events](docs/hpa_events.png)

## Problems I ran into

* At first the new pods were getting no traffic. Kubernetes balances per TCP connection, and Locust was keeping the same connection open for each user, so I added `Connection: close` to every request.
* My first version did 50,000 hashing rounds per request and one pod was already overloaded with 5 users, so there was no normal baseline to compare to. I changed it to 25,000.
* Locust users wait for the response before sending the next request, so when the single pod got slow, users also sent fewer requests. The 18 req/s in run A matches Little's law: 40 / (0.75 s wait + 1.47 s response).
* Some Kubernetes images were hard to download from China, I needed a VPN for the first setup.
* Run B had one failed request, during the scale down. Probably a pod was removed while it still had a connection.

## Project structure

```
app/main.py              the web service (GET / and GET /work)
Dockerfile
k8s/app.yaml             Deployment and Service
k8s/hpa.yaml             autoscaler
loadtest/stages.py       load profile
loadtest/locustfile.py   Locust test
tools/run_experiment.py  runs Locust and records pods, HPA, CPU and memory
tools/plot_results.py    makes the charts and tables
results/                 data from every run (memory_check is the extra memory run)
docs/                    diagram and screenshot
```

## How to run it

I ran this on Windows 11 with Docker Desktop (WSL 2), minikube 1.39 and Python 3.13.

```
minikube start --driver=docker --memory=4096 --cpus=2
minikube addons enable metrics-server

pip install -r requirements.txt

docker build -t cloud-app:1.0 .
minikube image load cloud-app:1.0
kubectl apply -f k8s/app.yaml
```

In a second terminal open the tunnel and keep it open:

```
minikube service cloud-app-svc --url
```

Then run the tests with the URL it gives you (each one takes about 11 minutes):

```
kubectl scale deployment cloud-app --replicas=1
python tools/run_experiment.py --name A_fixed_1 --host URL

kubectl apply -f k8s/hpa.yaml
python tools/run_experiment.py --name B_hpa --host URL

kubectl delete hpa cloud-app-hpa
kubectl scale deployment cloud-app --replicas=6
python tools/run_experiment.py --name C_fixed_6 --host URL

python tools/plot_results.py
```

For a quick test you can set `LOAD_TIME_SCALE=0.1` first, then the whole run takes about a minute.

## Limitations

Everything ran on one laptop with a single node cluster, so pods were scaled but not machines, and the load generator used the same CPU as the cluster. I also ran each setup only once, and pod minutes are only a rough way to compare cost.

Amri Hamza, 2026
