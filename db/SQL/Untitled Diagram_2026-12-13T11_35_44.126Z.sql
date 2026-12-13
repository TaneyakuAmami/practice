CREATE TABLE IF NOT EXISTS "user" (
	"id" INTEGER NOT NULL,
	"e-mail" VARCHAR,
	"username" VARCHAR,
	"password" VARCHAR,
	"role" INTEGER,
	"create_time" TIMESTAMP,
	"update_time" TIMESTAMP,
	PRIMARY KEY("id"),
	CONSTRAINT "user_unique_0" UNIQUE ("e-mail")
);
