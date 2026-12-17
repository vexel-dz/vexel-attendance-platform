HOST ?= it@10.10.10.50

.PHONY: deploy test check backup restore-test logs ps

deploy:            ## upload + build + start on the server
	HOST=$(HOST) ./deploy/deploy.sh

test:              ## run the test suite inside the app container
	docker compose exec -T app python -m pytest -q

check:             ## migrations vs database drift check
	docker compose exec -T app alembic check

backup:            ## start the daily backup container
	docker compose -f compose.tools.yml --profile backup up -d backup

restore-test:      ## verify a backup restores correctly
	ssh $(HOST) "cd /opt/vexel-attendance && bash deploy/restore-test.sh"

logs:              ## tail the app logs
	ssh $(HOST) "cd /opt/vexel-attendance && docker compose logs -f app"

ps:                ## status of all services
	ssh $(HOST) "cd /opt/vexel-attendance && docker compose ps"
