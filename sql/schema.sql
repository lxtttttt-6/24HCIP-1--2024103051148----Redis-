-- 项目一：用 Redis 开发一个聊天室网站
-- MySQL 8.0 权威持久层建库建表脚本，可直接执行
CREATE DATABASE IF NOT EXISTS chatroom
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE chatroom;

CREATE TABLE IF NOT EXISTS accounts (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  nickname VARCHAR(32) NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  last_login_at DATETIME(3) NULL,
  status TINYINT NOT NULL DEFAULT 1 COMMENT '1=正常，0=停用',
  PRIMARY KEY (id),
  UNIQUE KEY uk_accounts_nickname (nickname)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='账号表，昵称唯一性的最终裁决';

CREATE TABLE IF NOT EXISTS messages (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  idem_key CHAR(36) NOT NULL COMMENT '幂等键，与 Redis 消息体共用',
  nickname VARCHAR(32) NOT NULL,
  content VARCHAR(500) NOT NULL,
  sent_at DATETIME(3) NOT NULL COMMENT '服务端接受消息时间',
  archived_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '归档写入 MySQL 时间',
  seq BIGINT UNSIGNED NOT NULL COMMENT '全局递增序号',
  PRIMARY KEY (id),
  UNIQUE KEY uk_messages_idem_key (idem_key),
  KEY idx_messages_sent_at (sent_at),
  KEY idx_messages_nickname_seq (nickname, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='历史消息表，幂等键唯一保证重复归档被丢弃';

CREATE TABLE IF NOT EXISTS audit_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  nickname VARCHAR(32) NOT NULL,
  action ENUM('login', 'logout') NOT NULL,
  ip VARCHAR(45) NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  KEY idx_audit_nickname_time (nickname, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='登录登出审计表';
