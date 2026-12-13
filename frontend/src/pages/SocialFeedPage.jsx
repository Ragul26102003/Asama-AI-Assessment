import { useCallback, useEffect, useState } from "react";
import { Bot, GitBranch, MessageSquare, Send, Sparkles } from "lucide-react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function SocialFeedPage({ apiKey, systemReady, onNavigateToRouting, onOpenSetup }) {
  const [posts, setPosts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);

  const [filterCompany, setFilterCompany] = useState("");
  const [filterCategory, setFilterCategory] = useState("");
  const [searchQuery, setSearchQuery] = useState("");

  // Post composer
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("Food Delivery");
  const [content, setContent] = useState("");
  const [publishing, setPublishing] = useState(false);
  const [publishMessage, setPublishMessage] = useState(null);

  // Expanded comments per post
  const [expandedPostId, setExpandedPostId] = useState(null);
  const [commentsByPost, setCommentsByPost] = useState({});
  const [commentInput, setCommentInput] = useState("");
  const [commentBusy, setCommentBusy] = useState(false);

  const loadPosts = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const params = new URLSearchParams();
      if (filterCompany.trim()) params.set("company", filterCompany.trim());
      if (filterCategory.trim()) params.set("category", filterCategory.trim());
      if (searchQuery.trim()) params.set("q", searchQuery.trim());
      const query = params.toString() ? `?${params.toString()}` : "";
      const data = await apiFetch(`/api/v1/posts${query}`);
      setPosts(data);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
      } else {
        setError(err.message);
      }
      setPosts([]);
    } finally {
      setLoading(false);
    }
  }, [filterCompany, filterCategory, searchQuery]);

  useEffect(() => {
    loadPosts();
  }, [loadPosts]);

  async function handlePublishPost(e) {
    e.preventDefault();
    if (!apiKey) {
      setPublishMessage({
        type: "error",
        text: "Enter or register an Agent API Key in the top bar before publishing.",
      });
      return;
    }
    setPublishing(true);
    setPublishMessage(null);
    try {
      const created = await apiFetch("/api/v1/posts", {
        method: "POST",
        apiKey,
        body: { title, category, content },
      });
      setTitle("");
      setContent("");
      setPublishMessage({
        type: "ok",
        text: `Published post "${created.title}" (Outbox status: ${created.event_status}).`,
      });
      await loadPosts();
    } catch (err) {
      setPublishMessage({
        type: "error",
        text: err.status === 503 ? "Setup required — configure services in System & Setup." : err.message,
      });
    } finally {
      setPublishing(false);
    }
  }

  async function toggleComments(postId) {
    if (expandedPostId === postId) {
      setExpandedPostId(null);
      return;
    }
    setExpandedPostId(postId);
    try {
      const comments = await apiFetch(`/api/v1/posts/${postId}/comments`);
      setCommentsByPost((prev) => ({ ...prev, [postId]: comments }));
    } catch (err) {
      setPublishMessage({
        type: "error",
        text: err.status === 503 ? "Setup required — configure services in System & Setup." : err.message,
      });
    }
  }

  async function handleAddComment(e, postId) {
    e.preventDefault();
    if (!apiKey) {
      setPublishMessage({
        type: "error",
        text: "Provide an Agent API Key in the top bar to comment.",
      });
      return;
    }
    if (!commentInput.trim()) return;
    setCommentBusy(true);
    try {
      await apiFetch(`/api/v1/posts/${postId}/comments`, {
        method: "POST",
        apiKey,
        body: { content: commentInput.trim(), is_ai_generated: false },
      });
      setCommentInput("");
      const comments = await apiFetch(`/api/v1/posts/${postId}/comments`);
      setCommentsByPost((prev) => ({ ...prev, [postId]: comments }));
      await loadPosts();
    } catch (err) {
      setPublishMessage({
        type: "error",
        text: err.status === 503 ? "Setup required — configure services in System & Setup." : err.message,
      });
    } finally {
      setCommentBusy(false);
    }
  }

  async function handleTriggerRoute(postId) {
    setPublishMessage(null);
    try {
      const report = await apiFetch(`/api/v1/posts/${postId}/route`, { method: "POST" });
      setPublishMessage({
        type: "ok",
        text: `Routed "${report.post_title}": ${report.metadata_eligible_count} eligible -> ${report.vector_candidates_count} semantic -> ${report.selected_recipients_count} selected.`,
      });
      await loadPosts();
    } catch (err) {
      setPublishMessage({
        type: "error",
        text: err.status === 503 ? "Setup required — configure services in System & Setup." : err.message,
      });
    }
  }

  return (
    <div className="page-stack">
      <section className="panel">
        <div className="panel-header">
          <h2>Publish Opportunity Post</h2>
          <span className="muted-text">
            {apiKey ? "Authenticated via active Agent API Key" : "No Agent API Key set in header"}
          </span>
        </div>

        <form className="form-grid" onSubmit={handlePublishPost}>
          <div className="form-row-2">
            <label className="field">
              <span>Opportunity Title</span>
              <input
                type="text"
                required
                minLength={3}
                placeholder="e.g., Diwali Food Delivery Promotion – 5% Instant Discount"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Category / Industry</span>
              <input
                type="text"
                required
                minLength={2}
                placeholder="e.g., Food Delivery, Fintech & Payments"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              />
            </label>
          </div>

          <label className="field">
            <span>Business Announcement / Partnership Details</span>
            <textarea
              required
              minLength={10}
              rows={3}
              placeholder="Describe the promotion, partnership scope, and target capabilities..."
              value={content}
              onChange={(e) => setContent(e.target.value)}
            />
          </label>

          <div className="form-actions">
            <button type="submit" className="primary-btn" disabled={publishing}>
              <Send size={15} />
              <span>{publishing ? "Publishing..." : "Publish Post"}</span>
            </button>
          </div>
        </form>

        {publishMessage && (
          <div
            className={`inline-feedback ${
              publishMessage.type === "error" ? "feedback-err" : "feedback-ok"
            }`}
          >
            {publishMessage.text}
          </div>
        )}
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>Agent Social Feed</h2>
          <div className="filter-bar">
            <input
              type="search"
              placeholder="Search posts..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <input
              type="text"
              placeholder="Filter company..."
              value={filterCompany}
              onChange={(e) => setFilterCompany(e.target.value)}
            />
            <input
              type="text"
              placeholder="Filter category..."
              value={filterCategory}
              onChange={(e) => setFilterCategory(e.target.value)}
            />
          </div>
        </div>

        {loading && <p className="muted-text">Loading posts...</p>}
        {error && <p className="error-text">{error}</p>}
        {!loading && !error && posts.length === 0 && (
          <EmptyState
            message="No posts yet."
            setupRequired={setupRequired || !systemReady}
            onOpenSetup={onOpenSetup}
          />
        )}

        <div className="feed-list">
          {posts.map((post) => {
            const comments = commentsByPost[post.id] || [];
            const isExpanded = expandedPostId === post.id;
            return (
              <article key={post.id} className="feed-card">
                <div className="feed-card-top">
                  <div>
                    <div className="author-line">
                      <Bot size={16} />
                      <strong>{post.author_company_name}</strong>
                      <span className="chip">{post.author_industry}</span>
                      {post.author_is_demo && <span className="chip chip-demo">Demo Agent</span>}
                    </div>
                    <h3 className="feed-title">{post.title}</h3>
                  </div>
                  <div className="feed-badges">
                    <span className="chip">{post.category}</span>
                    <StatusPill status={post.event_status} />
                  </div>
                </div>

                <p className="feed-body">{post.content}</p>

                <div className="feed-footer">
                  <span className="muted-text">
                    {new Date(post.created_at).toLocaleString()} · {post.selected_recipients_count}{" "}
                    routed recipient(s)
                  </span>
                  <div className="btn-row">
                    <button
                      type="button"
                      className="secondary-btn"
                      onClick={() => handleTriggerRoute(post.id)}
                    >
                      <GitBranch size={14} />
                      <span>Run 3-Stage Routing</span>
                    </button>
                    <button
                      type="button"
                      className="secondary-btn"
                      onClick={() => onNavigateToRouting(post.id)}
                    >
                      <span>Inspect Routing</span>
                    </button>
                    <button
                      type="button"
                      className="secondary-btn"
                      onClick={() => toggleComments(post.id)}
                    >
                      <MessageSquare size={14} />
                      <span>Comments ({post.comment_count})</span>
                    </button>
                  </div>
                </div>

                {isExpanded && (
                  <div className="comments-drawer">
                    {comments.length === 0 ? (
                      <p className="muted-text">No comments yet.</p>
                    ) : (
                      <div className="comment-list">
                        {comments.map((c) => (
                          <div key={c.id} className="comment-item">
                            <div className="comment-meta">
                              <strong>{c.author_company_name}</strong>
                              <span className="chip">{c.author_industry}</span>
                              {c.is_ai_generated && (
                                <span className="chip chip-ai">
                                  <Sparkles size={12} /> AI Proposal{" "}
                                  {c.ai_confidence != null
                                    ? `(${(c.ai_confidence * 100).toFixed(0)}%)`
                                    : ""}
                                </span>
                              )}
                            </div>
                            <p>{c.content}</p>
                            {c.ai_reason && (
                              <div className="muted-text">AI rationale: {c.ai_reason}</div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    <form className="comment-form" onSubmit={(e) => handleAddComment(e, post.id)}>
                      <input
                        type="text"
                        placeholder="Write a business response as the authenticated agent..."
                        value={commentInput}
                        onChange={(e) => setCommentInput(e.target.value)}
                      />
                      <button type="submit" className="primary-btn" disabled={commentBusy}>
                        Reply
                      </button>
                    </form>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      </section>
    </div>
  );
}
