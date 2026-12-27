package com.codeclinic.statistics.controller;

import com.codeclinic.common.ApiResult;
import com.codeclinic.security.CurrentUser;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/statistics")
public class StatisticsController {
    private final JdbcTemplate jdbc;

    public StatisticsController(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public record LanguageCount(String language, long count) {}
    private record Totals(long total, long analyzed, long pending) {}
    private record Attempts(long succeeded, long failed) {}

    @GetMapping
    @Transactional(readOnly = true)
    public ApiResult<Map<String, Object>> statistics() {
        long userId = CurrentUser.id();
        Totals totals = jdbc.queryForObject("""
                SELECT COUNT(*), COUNT(CASE WHEN status=2 THEN 1 END),
                       COUNT(CASE WHEN status IN (0,3) THEN 1 END)
                FROM wrong_question WHERE user_id=?
                """, (rs, row) -> new Totals(rs.getLong(1), rs.getLong(2), rs.getLong(3)), userId);
        List<LanguageCount> languages = jdbc.query("""
                SELECT language, COUNT(*) AS amount FROM wrong_question
                WHERE user_id=? GROUP BY language ORDER BY amount DESC, language
                """, (rs, row) -> new LanguageCount(rs.getString(1), rs.getLong(2)), userId);
        // 每个已结束的解析任务计一次，包括失败和中断任务。内部重试不重复计数。
        Attempts attempts = jdbc.queryForObject("""
                SELECT COUNT(CASE WHEN r.status=1 THEN 1 END)
                           + COALESCE((SELECT succeeded FROM deleted_analysis_counts WHERE user_id=?), 0),
                       COUNT(CASE WHEN r.status=0 THEN 1 END)
                           + COALESCE((SELECT failed FROM deleted_analysis_counts WHERE user_id=?), 0)
                FROM analysis_record r JOIN wrong_question q ON q.id=r.wrong_question_id
                WHERE q.user_id=?
                """, (rs, row) -> new Attempts(rs.getLong(1), rs.getLong(2)), userId, userId, userId);
        return ApiResult.success(Map.of(
                "totalQuestions", totals.total(),
                "analyzedQuestions", totals.analyzed(),
                "pendingQuestions", totals.pending(),
                "completionRate", totals.total() == 0 ? 0 : Math.round(totals.analyzed() * 10000.0 / totals.total()) / 100.0,
                "languageDistribution", languages,
                "successfulAnalyses", attempts.succeeded(),
                "failedAnalyses", attempts.failed(),
                "totalAnalyses", attempts.succeeded() + attempts.failed()));
    }
}
