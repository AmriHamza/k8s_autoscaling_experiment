from locust import HttpUser, LoadTestShape, between, task

from stages import stage_bounds


class WebUser(HttpUser):
    wait_time = between(0.5, 1.0)

    @task
    def work(self):
        self.client.get("/work", name="/work", headers={"Connection": "close"}, timeout=15)


class SteppedLoad(LoadTestShape):
    spawn_rate = 10

    def tick(self):
        run_time = self.get_run_time()
        for _name, _start, end, users in stage_bounds():
            if run_time < end:
                return users, self.spawn_rate
        return None
