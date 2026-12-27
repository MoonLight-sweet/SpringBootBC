package com.codeclinic.question.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.codeclinic.question.entity.WrongQuestion;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Update;

public interface WrongQuestionMapper extends BaseMapper<WrongQuestion> {
    @Update("""
            UPDATE question_review SET state='todo', streak=0, next_review_at=NULL, last_review_at=NULL
            WHERE question_id=#{id} AND user_id=#{userId}
            """)
    void resetSchedule(@Param("id") long id, @Param("userId") long userId);

    @Insert("""
            INSERT INTO deleted_analysis_counts(user_id, succeeded, failed)
            SELECT owner_id, ok_count, fail_count FROM (
                SELECT q.user_id AS owner_id, COUNT(CASE WHEN r.status=1 THEN 1 END) AS ok_count,
                       COUNT(CASE WHEN r.status=0 THEN 1 END) AS fail_count
                FROM wrong_question q JOIN analysis_record r ON r.wrong_question_id=q.id
                WHERE q.id=#{id} AND q.user_id=#{userId}
                GROUP BY q.user_id
            ) AS counts
            ON DUPLICATE KEY UPDATE succeeded=succeeded+ok_count, failed=failed+fail_count
            """)
    void archiveCounts(@Param("id") long id, @Param("userId") long userId);
}
