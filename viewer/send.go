package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type SendResult struct {
	EventID   string `json:"event_id"`
	Sent      bool   `json:"sent"`
	Delivered bool   `json:"delivered"`
	Opened    bool   `json:"opened"`
	Note      string `json:"note,omitempty"`
}

func resolveSender() string {
	host, err := os.Hostname()
	if err != nil || strings.TrimSpace(host) == "" {
		return "beacon-viewer"
	}
	return "beacon-viewer-" + host
}

func localSessionID(beaconDir string) string {
	if beaconDir == "" {
		return ""
	}
	raw, err := os.ReadFile(filepath.Join(beaconDir, "session.json"))
	if err != nil {
		return ""
	}
	var rec struct {
		SessionID string `json:"session_id"`
	}
	if err := json.Unmarshal(raw, &rec); err != nil {
		return ""
	}
	return rec.SessionID
}

func (c *CloudSource) SendPrompt(recipientSessionID, text, senderSessionID string) (
	*SendResult, error) {

	if strings.TrimSpace(text) == "" {
		return nil, errors.New("送る文面が空です")
	}
	if recipientSessionID == "" {
		return nil, errors.New("宛先のセッションが分かりません")
	}
	if senderSessionID == "" {
		return nil, errors.New("送り主のセッションが分かりません")
	}
	body := map[string]any{
		"channel":           "dm",
		"sender_session_id": senderSessionID,
		"delivery":          "propose-to-ai",
		"payload": map[string]any{
			"text":                 text,
			"recipient_session_id": recipientSessionID,
		},
	}
	raw, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequest("POST",
		strings.TrimRight(c.API, "/")+"/api/projects/"+c.ProjectID+"/bus",
		bytes.NewReader(raw))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+c.Token)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		var detail struct {
			Error string `json:"error"`
			Hint  string `json:"hint"`
		}
		json.NewDecoder(resp.Body).Decode(&detail)
		msg := detail.Error
		if detail.Hint != "" {
			msg += " (" + detail.Hint + ")"
		}
		if msg == "" {
			msg = fmt.Sprintf("応答 %d", resp.StatusCode)
		}
		return nil, errors.New("送れませんでした: " + msg)
	}
	var ev struct {
		EventID string `json:"event_id"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&ev); err != nil {
		return nil, err
	}
	return &SendResult{EventID: ev.EventID, Sent: true}, nil
}

func (c *CloudSource) CheckReceipt(eventID string) (*SendResult, error) {
	var ev struct {
		CreatedAt   string `json:"created_at"`
		DeliveredAt string `json:"delivered_at"`
		OpenedAt    string `json:"opened_at"`
	}
	err := c.get("/api/projects/"+c.ProjectID+"/bus/"+eventID, &ev)
	if err != nil {
		return nil, err
	}
	res := &SendResult{
		EventID:   eventID,
		Sent:      ev.CreatedAt != "",
		Delivered: ev.DeliveredAt != "",
		Opened:    ev.OpenedAt != "",
	}
	if !res.Delivered {
		res.Note = "相手がまだ受け取っていません。受信の仕組みが止まっている可能性があります"
	} else if !res.Opened {
		res.Note = "受け取られましたが、まだ読まれていません"
	}
	return res, nil
}

func (c *CloudSource) waitForReceipt(eventID string) *SendResult {
	time.Sleep(4 * time.Second)
	res, err := c.CheckReceipt(eventID)
	if err != nil {
		return &SendResult{EventID: eventID, Sent: true,
			Note: "送りましたが、届いたかどうかを確かめられませんでした"}
	}
	return res
}
