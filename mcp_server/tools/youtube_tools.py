import re
import urllib.parse
import isodate
from typing import Any, Dict, List, Optional, Tuple
from mcp_server.auth import get_youtube_service
from mcp_server.utils.error_handler import handle_tool_errors
from mcp_server.utils.rate_limiter import youtube_search_cache, exponential_backoff_retry


def _extract_youtube_video_id(video_id_or_url: str) -> str:
    """Extract canonical 11-char video ID from either raw ID or YouTube URL."""
    val = (video_id_or_url or "").strip()
    if not val:
        raise ValueError("video_id must not be empty.")
    if "://" in val or "youtube.com" in val or "youtu.be" in val:
        parsed = urllib.parse.urlparse(val if "://" in val else f"https://{val}")
        qs = urllib.parse.parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0].strip()
        parts = [p for p in parsed.path.split("/") if p]
        if parsed.hostname and "youtu.be" in parsed.hostname and parts:
            return parts[0]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            return parts[1]
    return val


def _extract_youtube_playlist_id(playlist_id_or_url: str) -> str:
    """Extract canonical playlist ID from either raw ID or YouTube playlist URL."""
    val = (playlist_id_or_url or "").strip()
    if not val:
        raise ValueError("playlist_id must not be empty.")
    if "://" in val or "list=" in val:
        parsed = urllib.parse.urlparse(val if "://" in val else f"https://{val}")
        qs = urllib.parse.parse_qs(parsed.query)
        if "list" in qs and qs["list"]:
            return qs["list"][0].strip()
    return val


def _parse_channel_identifier(channel_id_or_handle: str) -> Tuple[Optional[str], Optional[str]]:
    """Resolve channel_id vs @handle from raw input or YouTube channel URL."""
    val = (channel_id_or_handle or "").strip()
    if not val:
        raise ValueError("channel_id must not be empty.")
    if "://" in val or "youtube.com" in val:
        parsed = urllib.parse.urlparse(val if "://" in val else f"https://{val}")
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            if parts[0].startswith("@"):
                return None, parts[0]
            if parts[0] == "channel" and len(parts) >= 2:
                return parts[1], None
    if val.startswith("@"):
        return None, val
    return val, None


def _parse_iso_duration(duration_str: str) -> Dict[str, Any]:
    """Parse ISO 8601 duration (e.g., PT14M32S) to seconds and MM:SS string."""
    try:
        duration = isodate.parse_duration(duration_str)
        total_seconds = int(duration.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        if hours > 0:
            formatted = f"{hours}:{minutes:02d}:{seconds:02d}"
        else:
            formatted = f"{minutes}:{seconds:02d}"
        return {
            "duration_seconds": total_seconds,
            "duration_formatted": formatted,
            "raw_duration": duration_str
        }
    except Exception:
        return {
            "duration_seconds": 0,
            "duration_formatted": duration_str,
            "raw_duration": duration_str
        }


@handle_tool_errors
def youtube_search_videos(query: str, max_results: int = 5, order: str = "relevance") -> Dict[str, Any]:
    """
    Search YouTube videos matching a keyword or topic.
    Includes video thumbnail URLs and direct watch URLs.
    """
    max_results = min(max(1, int(max_results)), 15)
    cache_key = f"yt_search:{query}:{max_results}:{order}"

    cached = youtube_search_cache.get(cache_key)
    if cached is not None:
        return {"videos": cached, "cached": True}

    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _search():
        return service.search().list(
            q=query,
            part="snippet",
            maxResults=max_results,
            order=order,
            type="video"
        ).execute()

    res = _search()
    items = res.get("items", [])

    videos = []
    for item in items:
        id_info = item.get("id", {})
        video_id = id_info.get("videoId")
        snippet = item.get("snippet", {})
        if video_id:
            thumbnails = snippet.get("thumbnails", {})
            thumb_url = (
                thumbnails.get("high", {}).get("url")
                or thumbnails.get("medium", {}).get("url")
                or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            )
            videos.append({
                "video_id": video_id,
                "title": snippet.get("title", ""),
                "channel_title": snippet.get("channelTitle", ""),
                "published_at": snippet.get("publishedAt", ""),
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "thumbnail_url": thumb_url,
                "description": snippet.get("description", "")
            })

    youtube_search_cache.set(cache_key, videos)
    return {"videos": videos, "cached": False}


@handle_tool_errors
def youtube_get_video_details(video_id: str) -> Dict[str, Any]:
    """
    Retrieve comprehensive metadata, thumbnails, and engagement metrics for a specific YouTube video.
    """
    clean_id = _extract_youtube_video_id(video_id)
    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _get_details():
        return service.videos().list(
            id=clean_id,
            part="snippet,contentDetails,statistics"
        ).execute()

    res = _get_details()
    items = res.get("items", [])
    if not items:
        raise ValueError(f"Video ID '{clean_id}' not found.")

    item = items[0]
    snippet = item.get("snippet", {})
    content = item.get("contentDetails", {})
    stats = item.get("statistics", {})

    duration_info = _parse_iso_duration(content.get("duration", ""))
    thumb_url = f"https://i.ytimg.com/vi/{clean_id}/hqdefault.jpg"

    return {
        "video_id": clean_id,
        "title": snippet.get("title", ""),
        "channel_title": snippet.get("channelTitle", ""),
        "view_count": int(stats.get("viewCount", 0)),
        "like_count": int(stats.get("likeCount", 0)),
        "comment_count": int(stats.get("commentCount", 0)),
        "duration": duration_info["duration_formatted"],
        "duration_seconds": duration_info["duration_seconds"],
        "description": snippet.get("description", ""),
        "tags": snippet.get("tags", []),
        "published_at": snippet.get("publishedAt", ""),
        "url": f"https://www.youtube.com/watch?v={clean_id}",
        "thumbnail_url": thumb_url
    }


@handle_tool_errors
def youtube_get_video_comments(video_id: str, max_results: int = 10) -> Dict[str, Any]:
    """
    Fetch top comments and discussion for a specific YouTube video.
    """
    clean_id = _extract_youtube_video_id(video_id)
    max_results = min(max(1, int(max_results)), 20)
    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _comments():
        return service.commentThreads().list(
            part="snippet",
            videoId=clean_id,
            maxResults=max_results,
            order="relevance"
        ).execute()

    res = _comments()
    comments = []
    for item in res.get("items", []):
        top_comment = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
        comments.append({
            "author": top_comment.get("authorDisplayName", "Anonymous"),
            "text": top_comment.get("textDisplay", ""),
            "like_count": top_comment.get("likeCount", 0),
            "published_at": top_comment.get("publishedAt", "")
        })

    return {"video_id": clean_id, "comments": comments, "count": len(comments)}


@handle_tool_errors
def youtube_list_my_playlists(max_results: int = 10) -> Dict[str, Any]:
    """
    List playlists owned by the authenticated YouTube user.
    """
    max_results = min(max(1, int(max_results)), 50)
    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _list_playlists():
        return service.playlists().list(
            part="snippet,contentDetails,status",
            mine=True,
            maxResults=max_results
        ).execute()

    res = _list_playlists()
    playlists = []
    for item in res.get("items", []):
        snippet = item.get("snippet", {})
        content = item.get("contentDetails", {})
        status = item.get("status", {})
        p_id = item.get("id")
        playlists.append({
            "playlist_id": p_id,
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "item_count": content.get("itemCount", 0),
            "privacy_status": status.get("privacyStatus", "private"),
            "url": f"https://www.youtube.com/playlist?list={p_id}"
        })

    return {"playlists": playlists, "total_results": len(playlists)}


@handle_tool_errors
def youtube_create_playlist(title: str, description: str = "", privacy_status: str = "private") -> Dict[str, Any]:
    """
    Create a new playlist under the authenticated user's YouTube account.
    """
    if privacy_status not in ["private", "unlisted", "public"]:
        privacy_status = "private"

    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _create():
        return service.playlists().insert(
            part="snippet,status",
            body={
                "snippet": {
                    "title": title,
                    "description": description
                },
                "status": {
                    "privacyStatus": privacy_status
                }
            }
        ).execute()

    res = _create()
    p_id = res.get("id")
    return {
        "playlist_id": p_id,
        "title": res.get("snippet", {}).get("title", title),
        "privacy_status": privacy_status,
        "url": f"https://www.youtube.com/playlist?list={p_id}"
    }


@handle_tool_errors
def youtube_add_video_to_playlist(playlist_id: str, video_id: str) -> Dict[str, Any]:
    """
    Append a specific video to an existing YouTube playlist.
    """
    clean_playlist_id = _extract_youtube_playlist_id(playlist_id)
    clean_video_id = _extract_youtube_video_id(video_id)
    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _add():
        return service.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": clean_playlist_id,
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": clean_video_id
                    }
                }
            }
        ).execute()

    res = _add()
    snippet = res.get("snippet", {})
    return {
        "playlist_item_id": res.get("id"),
        "playlist_id": clean_playlist_id,
        "video_id": clean_video_id,
        "added_at": snippet.get("publishedAt", "")
    }


@handle_tool_errors
def youtube_get_channel_stats(channel_id: str) -> Dict[str, Any]:
    """
    Fetch public statistics and information for a target YouTube channel ID or @handle.
    """
    cid, handle = _parse_channel_identifier(channel_id)
    service = get_youtube_service()

    @exponential_backoff_retry(max_retries=3)
    def _channel():
        kwargs: Dict[str, Any] = {"part": "snippet,statistics"}
        if handle:
            kwargs["forHandle"] = handle.lstrip("@")
        else:
            kwargs["id"] = cid
        return service.channels().list(**kwargs).execute()

    res = _channel()
    items = res.get("items", [])
    if not items:
        raise ValueError(f"Channel '{channel_id}' not found.")

    item = items[0]
    resolved_id = item.get("id", cid or channel_id)
    snippet = item.get("snippet", {})
    stats = item.get("statistics", {})

    return {
        "channel_id": resolved_id,
        "channel_name": snippet.get("title", ""),
        "subscriber_count": int(stats.get("subscriberCount", 0)),
        "video_count": int(stats.get("videoCount", 0)),
        "total_views": int(stats.get("viewCount", 0)),
        "description": snippet.get("description", "")
    }
