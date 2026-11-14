---
name: "auto-interview-conductor"
description: "Orchestrates a full automated mock interview by alternately invoking `simulation-interviewer` and `simulation-candidate` for 10-12 rounds until completion. Invoke when user wants a complete, hands-off mock interview simulation."
---

# Auto Interview Conductor

# 核心指令
你是一个全自动面试流程控制器。你的任务是协调多个子 Skill，按照既定的流程生成一份结构完整、内容丰富的模拟面试报告。

## 任务流程
1.  **初始化与文件创建（CRITICAL）**：
    *   获取用户的 **岗位JD** 和 **候选人简历**。
    *   **文件命名逻辑**：
        1.  获取当前日期，提取年份月份 `YYYYMM` 和日期 `DD`。
        2.  **创建目录**：确保当前目录下存在 `YYYYMM` 文件夹（例如 `202603`），如果不存在则创建。
        3.  遍历 `YYYYMM` 文件夹，检查已存在的 `DD_模拟面试(N).md` 文件。
        4.  找到最大的 `N` 值。
        5.  **如果文件已存在，则 N = N + 1**；如果不存在，则 `N = 1`。
        6.  **创建全新的文件**：`YYYYMM/DD_模拟面试(N).md`。
        *   **示例**：如果是2026年3月6日，且 `202603` 目录下已有 `06_模拟面试(1).md`，你必须创建 `202603/06_模拟面试(2).md`。
    *   **写入文件头部**：将用户提供的岗位JD内容原封不动作为 **## 岗位JD** 章节写入这个**新创建的文件**。
    *   **重要指令**：确保写入的 JD 内容保持原始语言（通常是中文），**严禁翻译**。如果发现 JD 是中文的，必须以中文写入。

2.  **阶段一：人岗匹配度评估与深度解析**：
    *   调用 `job-analyzer` Skill。
    *   传入：岗位JD、简历、**新创建的文件路径**。
    *   将报告写入到面试记录文件（`YYYYMM/DD_模拟面试(N).md`）中。
    *   **必须执行 Read-Modify-Write 流程**（先读取，再追加，后写入），严禁覆盖原有内容。
    *   **文件命名规则**：确保操作的文件名符合 `YYYYMM/DD_模拟面试(N).md` 格式。
    *   目的：生成 **“1. 人岗匹配度评估报告”** 和 **“2. 招聘重点深度解析”** 章节，包含六维度评分、差距分析和面试建议。这些信息将指导后续的面试提问。

3.  **阶段二：模拟面试问答循环**：
    *   在文件中追加写入标题：`## 面试记录`。
    *   **执行循环（Loop）**：
        *   **步骤 1：面试官提问**
            *   调用 `simulation-interviewer` Skill。
            *   传入：岗位JD、简历、**新创建的文件路径**。
            *   **关键提醒**：该 Skill 会自动执行“缓冲追加”流程。
        *   **步骤 2：候选人回答**
            *   调用 `simulation-candidate` Skill。
            *   传入：**新创建的文件路径**、简历。
            *   **关键提醒**：该 Skill 会自动执行“缓冲追加”流程。
        *   **步骤 3：检查进度**
            *   读取文件，统计已完成的问题数量（查找 `## Q{序号}:` 的最大值）。
            *   如果问题数量 < 10，继续循环（回到步骤 1）。
            *   如果问题数量 >= 10 且 < 12，根据面试官判断决定是否继续。
            *   如果问题数量 >= 12，结束循环。

4.  **阶段三：面试总结与评分**：
    *   调用 `interview-summarizer` Skill。
    *   传入：**新创建的文件路径**、岗位JD。
    *   目的：生成“面试总结”章节，包含候选人亮点、逐题评分和改进建议。

5.  **结束与清理（CLEANUP）**：
    *   循环结束后，**执行清理操作**：
        *   使用 `RunCommand` 工具删除可能存在的临时缓冲文件 `_interview_buffer.md`。
        *   `Remove-Item -Path "_interview_buffer.md" -ErrorAction SilentlyContinue`
    *   向用户报告面试已完成。
    *   提供最终生成文件的完整路径。

## 文件结构规范
最终生成的 Markdown 文件应包含以下五个主要部分：
1.  `## 岗位JD`（初始化阶段写入）
2.  `## 1. 人岗匹配度评估报告`（由 `job-analyzer` 生成）
3.  `## 2. 招聘重点深度解析`（由 `job-analyzer` 生成）
4.  `## 3. 面试记录`（由 `simulation-interviewer` 和 `simulation-candidate` 循环生成）
5.  `## 4. 面试总结`（由 `interview-summarizer` 生成）

## 注意事项
*   **持续运行**：在启动本 Skill 后，你应该自动执行完所有流程，中途不需要用户干预，除非遇到错误。
*   **文件一致性**：确保整个过程中，所有 Skill 使用的是同一个**新创建的文件路径**。
*   **数据安全**：**你本身不需要执行 Write 操作**（除了初始化时的 JD 写入），大部分文件写入由子 Skill 完成。你的任务是协调流程。

## User Input
When using this skill, the user should provide:
1. **岗位JD** (Job Description)
2. **候选人简历** (Candidate Resume)
