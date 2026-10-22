# Report Intelligent Donation Allocation Assistant

## 0. Topic Selection and Team Discussion

### 0.1. Brainstorming Process

Before choosing the project topic, our team divided six members into three smaller groups. Each group discussed different ideas, identified the main problems, and considered the strengths and limitations of the proposed topics. We then shared our ideas with the whole team and discussed which topic would be suitable for the Computational Thinking project.

The three groups were:

- **Group 1:** Nguyễn Công Danh and Trần Ngọc Hà Thành.
- **Group 2:** Huỳnh Minh Thư and Nguyễn Võ Minh Trí.
- **Group 3:** Nguyễn Duy Luân and Phạm Minh Tiến.

The proposed topics included a donation allocation assistant, a waste recognition and sorting system, a kitchen food and expiry-date assistant, a travel planning assistant, a study-focus website, and a course registration assistant. During the discussion, we considered the real-world problem behind each idea, its possible benefits, the difficulty of obtaining reliable data, and whether the problem could be studied through Computational Thinking.

### 0.2. Discussion of the Proposed Topics

The **donation allocation assistant** was proposed to address a possible mismatch between donated items and the needs of recipients. For example, a donation program may have several items available, but not every item is suitable for every request. The team also identified important difficulties: defining a good allocation, obtaining correct information, and choosing an initial solution for later comparison.

The **waste recognition and sorting system** could help people identify different types of waste and choose suitable ways to handle them. However, the team noted that real waste may be dirty, damaged, mixed, or partly hidden. These conditions could make image recognition difficult and could cause incorrect results.

The **kitchen food management assistant** focused on tracking stored food and expiry dates to reduce forgotten or wasted food. This idea was considered useful in daily life, but the team was concerned that expiry-date checking and basic sorting might not provide enough computational depth. Some food also has no clear expiry date, making the input information uncertain.

The **travel planning assistant** aimed to help users prepare travel plans, destinations, and activities. The idea could support many different needs, but its scope was broad. Changes in weather, transport, and service availability could also make the proposed plans difficult to keep accurate.

The **study-focus website** was intended to help students reduce distractions while studying. The team found the idea easy to understand and useful for students, but its effect could be limited if users simply switched to another device.

The **course registration assistant** was proposed to help students consider prerequisites, class schedules, and possible timetable conflicts. It involved meaningful constraints, but the team noted difficulties related to changing class availability, personal preferences, and inconsistent course data.

### 0.3. Final Topic Selection

After discussing the ideas and their limitations, the team selected **Intelligent Donation Allocation Assistant** as the project topic. This decision was based on three main reasons.

First, the problem has a clear practical purpose. The proposed assistant could support organizers of small donation programs by helping them compare available items with requests from recipients. Second, the allocation problem includes different conditions and possible conflicts, so the team can explore more than one solution instead of following only a fixed rule. Third, the topic allows us to prepare representative test cases and compare the results of different allocation methods.

The team also recognized that the project has limitations. The quality of the allocation depends on correct information about donated items and requests. In addition, the meaning of a "good" or "fair" allocation must be discussed and clearly defined. Therefore, the selected topic is a starting point for further study, not a claim that the problem has already been solved.

In the future, the general idea might be expanded to support more complex donation needs, including situations after natural disasters. This is only a possible future direction, not part of the confirmed scope of the initial project.

## 1. Ill-Defined Problem

In a donation program, the items we receive do not always match what the recipients need. Some requests may compete for the same item, some items only suit certain groups of people, and information about size, condition or how urgent a need is may be missing. The coordinator has to decide how to share out the items, but there is no agreed rule for what a "good" allocation looks like.
 
This is an ill-defined problem because the goals can be unclear or can conflict with each other: we may want to help as many people as possible, leave as few items unused as possible, give priority to special needs, and be fair, but we cannot always achieve all of these at the same time. The data sources and the scope are also unclear if we only say "donations for people in difficult situations".

## 2. Well-Defined Problem

### 2.1. Proposed Problem Statement
 
We have a limited stock of donated items and a list of valid requests in the same activity. The goal is to propose an allocation where each item is given to at most one request, and each request receives at most one suitable item. The allocation must not break any required condition, and it should satisfy as many requests as possible. When several solutions reach the same goal, the team needs to agree on a secondary rule to choose between them. When there is not enough data, or when no allocation is possible, the system must explain this clearly.
 
### 2.2. Users and Stakeholders
 
- **Coordinator:** enters and confirms information, chooses the allocation rules, reviews the suggestions, and approves or adjusts the results.
- **Donor:** gives correct information about the item and how much it has been used.
- **Recipient:** gives their needs, their required conditions, and whether they accept substitutes; they only provide the minimum personal data.
- **Organizers:** set or approve the priority rules, handle disputes, and are responsible for the real-life distribution.
### 2.3. Inputs
 
- **Item list:** item ID, item type, size/capacity if relevant, condition, quantity, and status (available / reserved / delivered).
- **Request list:** request ID, type of item needed, required conditions, quantity within the proposed scope, accepted substitutes, and whether the request is valid.
- **Rules agreed by the coordinator:** minimum quality of an item, conditions that must not be broken, the selection goal, and how to handle ties.
- **Data sources:** item and request tables provided, with permission, by the team or a partner organization; a set of made-up test cases (simulated data).
### 2.4. Outputs
 
- **Suggested allocation list:** which item is suggested for which request, and the main reason.
- **List of unmet requests with reasons:** the item type is missing, the conditions are not met, the request lost to another one, or information is missing.
- **Unallocated items and status of committed/delivered items;** warnings when there is a conflict or not enough information to decide.
- **Simple evaluation results,** for example the number of requests satisfied, the number of conditions broken, and a comparison with the original method.
### 2.5. Constraints and Non-Goals
 
- A single item cannot be given to two requests, and items that are not confirmed as usable cannot be allocated. If items are entered as a batch (for example, 5 identical backpacks), we must count them as 5 real units when allocating.
- In the first version, one recipient has only one valid request in the same round, and we must check for duplicate requests. Otherwise, maximizing the number of requests does not always mean helping more people.
- The required conditions of a request must be met. If something is unclear, we ask for more information and do not guess.
- Items that have already been delivered cannot be taken back automatically. Items that are reserved can only be reallocated if the responsible person agrees.
- The system does not judge people's personal situations automatically, does not collect sensitive data that is not needed, and does not let AI decide which person is suitable.
- We do not cover transport, money donations, large warehouse networks, food, medicine, medical equipment, or emergency relief situations.
### 2.6. Success Criteria
 
- **Fulfillment rate:** the number of valid requests that get one suitable item, divided by the total number of valid requests in the test set. This number must be compared on the same dataset and with the same rules.
- **Condition violations:** the number of suggestions with the wrong type, size or condition, or where one item is given twice. The design goal is zero violations of required constraints in the test cases.
- **Improvement over the original idea:** compare the number of requests satisfied by the new method with the simple allocation method we started with.
- **Explanations and handling of missing data:** check whether the system can explain why a request was not satisfied, and whether it asks for clarification when needed.

## 3. Initial Four Pillars of Computational Thinking

The team discussed the four pillars of Computational Thinking in three smaller groups. We found that the proposed ideas shared several common points, but some details still need further study. The following is our **initial combined approach**. It may be changed after the problem scope is confirmed and the first test cases are prepared.

### 3.1. Decomposition

**Decomposition** means dividing a large problem into smaller parts that are easier to understand and solve. For our topic, the team first considered to **categorized by processing stage** three main areas: donated items, requests for items, and the allocation process. We then divided the allocation process into more specific tasks.

The first task is **recording and checking donated items**. The organizer needs information such as item type, quantity, size when relevant, condition, and availability. Items that cannot be used should not be included in allocation suggestions.

The second task is **collecting and checking requests**. The system needs to identify what item is requested and which conditions must be met. Missing or unclear information should be marked for clarification. Duplicate requests also need to be checked to avoid repeated allocation by mistake.

The third task is **checking compatibility** between items and requests. For example, a jacket should only be suggested when its size and condition meet the confirmed requirements. If the recipient accepts an alternative, that option may also be considered.

The fourth task is **handling conflicts and choosing an allocation method**. A conflict occurs when several requests need the same limited item. The system must compare possible choices instead of automatically assigning an item without considering other requests.

The final task is **reviewing and confirming the result**. The proposed allocation must be checked for invalid matches and duplicate assignments. The organizer should be able to see the suggested results, understand the reasons, and approve or adjust them before distribution.

By separating these tasks, the team can identify which part causes a problem and improve it without changing the whole system at once.

### 3.2. Pattern Recognition

**Pattern Recognition** means finding similarities, repeated situations, or common structures in a problem. It can also help us learn from solutions to similar problems.

In our initial discussion, we identified several patterns that may appear in donation allocation. Different requests may ask for the same type of item. One donated item may be suitable for several requests, while some requests may have only one suitable item. Other requests may accept different alternatives. These repeated situations suggest that the team should not treat every request as a completely separate problem.

We also identified possible patterns in **missing information**. Some item records may not include size or condition, and some requests may be too general. Such cases can be grouped and handled through a common clarification process before allocation.

The discussion also raised possible patterns in donation supply and demand, such as differences between donation periods or between receiving locations. However, these are **ideas to investigate**, not findings confirmed by our team. They should only become part of the system if suitable data is available.

A useful common structure is the relationship between a set of items and a set of requests. If an item satisfies a request, the two can be connected as a compatible pair. This may allow us to study matching methods used for other allocation problems. The team still needs to check whether such methods fit the final problem scope.

### 3.3. Abstraction

**Abstraction** means keeping the information that affects a decision and removing unnecessary details. For our project, it helps the team describe different donated items and requests in a consistent way.

A donated item can be represented by its **item ID, type, quantity, relevant size or features, condition, and availability status**. A request can be represented by its **request ID, required item type, required conditions, accepted alternatives, and request status**. The allocation result can record which item is assigned to which request and why the decision was suggested.

For example, when matching a backpack with a request, its size and ability to hold the required objects may matter more than its brand or color. However, a feature should not be ignored if the request clearly makes it necessary. The team must also distinguish between information that is **confirmed to be false**, **confirmed to be true**, and **not yet known**. Missing information should not be treated as a negative answer.

Personal stories and sensitive details about recipients are not necessary for the basic compatibility check. The assistant should not decide that one person deserves more support based only on an unverified personal story. Some contact or record information may still be needed by the organizer for real operations, but it does not need to be used as a factor in the allocation algorithm.

The goal of abstraction is not to store as little information as possible. It is to keep enough reliable information to make and explain correct allocation decisions.

### 3.4. Algorithm Design

**Algorithm Design** means creating a clear sequence of steps to solve the problem. Based on the discussion, the team proposed the following general workflow:

1. Read the donated-item records and the list of requests.
2. Check important information and mark incomplete or duplicate records for review.
3. Remove unavailable items or items that do not meet the required conditions.
4. Identify the compatible item-request pairs.
5. Apply a selected allocation method to those compatible pairs.
6. Check that no item is assigned more than its available quantity and that required conditions are satisfied.
7. Show the proposed allocation, the requests that remain unmet, and the main reasons.
8. Let the organizer review and approve the final allocation.

This workflow describes the main steps, but **Step 5 still requires research and comparison**. In the meeting, the three smaller groups proposed different allocation solutions: First-Come, First-Served; Constraint-Aware Greedy; and Global Matching. These methods are explained in Section 4.

The team also noted that unclear requests should not be answered by guessing. The system should request more information when necessary. Approval from the organizer remains important because the assistant provides suggestions rather than making every final decision by itself.

## 4. Several Solutions and Directions to Explore

The team proposed three initial solutions for assigning donated items to requests. They approach the same allocation problem in different ways. We plan to compare them using the same data and conditions before deciding which method is most suitable.

For a simple first comparison, the team may use test cases in which **each request needs one item and each physical item can be assigned only once**. This is a proposed testing scope, not a final decision about the whole project. Cases involving multiple items for one request or different quantities will need a suitable model and may require different methods. The final assumptions must agree with Section 2.

#### Example for 3 solution to see the different excuting way between them:
##### Suppose a donation program has 4 backpacks in good condition and 5 valid requests. However, each backpack has different features, so not every item is suitable for every request.
Available items:

•	I1: 15 liters, waterproof, 450g.

•	I2: 25 liters, not waterproof, 550g.

•	I3: 25 liters, waterproof, 900g.

•	I4: 25 liters, not waterproof, 1,000g.

Requests (in registration order):

•	R1: Needs a large backpack (at least 20 liters).

•	R2: Needs a waterproof backpack.

•	R3, R4, R5: Each needs a lightweight backpack (at most 600g).

Therefore, R1 can receive I2, I3, or I4. R2 can receive I1 or I3. R3, R4, and R5 can only receive I1 or I2.

The team considers three allocation solutions.

#### Note: This is a simulated example with fixed selection rules, not an actual experimental result. The team will need more test cases to evaluate the solutions fairly.




### 4.1. Solution A: First-Come, First-Served (FCFS)
The first solution is **First-Come, First-Served**. The system checks requests in their registration order. For each request, it looks for an available item that satisfies its requirements and assigns one if possible.

This solution is simple, easy to understand, and easy to implement. It is also a useful **baseline**, which means an initial method that can be used to compare later solutions.

However, choosing an item for an early request can remove the only suitable item for a later request. For example, if one person accepts either a normal or a waterproof backpack, but another person requires a waterproof backpack, giving the waterproof one to the first request may leave the second request unmet. A different choice could satisfy both requests.

The team agreed that FCFS should **not** be described as always unfair or always ineffective. Its result depends on the requests, the items, and how a suitable item is chosen. This is why we want to test it instead of rejecting it immediately.

##### Applying this specifically to solved the example:
This method processes requests in registration order and selects the available suitable item with the smallest ID.

R1 receives I2, and R2 receives I1. 

After that, no lightweight backpack is available for R3, R4, or R5, although I3 and I4 remain unused.

Result: 2/5 requests satisfied (40%).


### 4.2. Solution B: Constraint-Aware Greedy

The second solution is **Constraint-Aware Greedy**. This method considers how many suitable choices each request has. A request with fewer suitable items may be processed before a request that can accept many alternatives.

For example, if Request A can only use one backpack and Request B can use several backpacks, the method may handle Request A first. This could reduce the risk of using its only suitable item for a more flexible request.

The method is still relatively easy to understand. It may improve the allocation in some situations where several requests compete for limited items. The team also discussed that it can be useful when some requests have strict conditions while others accept alternative items.

Its limitation is that **a good choice at one step does not guarantee the best overall result**. When several requests have the same number of choices, the order and item-selection rule may still affect the outcome. Therefore, this method also needs difficult test cases.
##### Applying this specifically to solved the example:
This method prioritizes requests with fewer suitable available items. 

If requests have the same number of choices, registration order is used. 

The suitable item with the smallest ID is selected.

R2 receives I1, R3 receives I2, and R1 receives I3. 

R4 and R5 cannot receive suitable items.

Result: 3/5 requests satisfied (60%).

This method performs better than FCFS in this example, but it is not optimal because R2 could receive I3 instead of I1.


### 4.3. Solution C: Global Matching

The third solution is **Global Matching**. Instead of processing requests only one by one, this method looks at all compatible item-request pairs and tries to find an allocation that satisfies the largest possible number of requests under the defined conditions.

In a basic one-item-per-request model, items and requests can be represented as two groups of nodes. A connection exists when an item is suitable for a request. The team can then investigate a **maximum bipartite matching** algorithm to find a maximum number of valid assignments in this model.

The main advantage is that the method considers the whole set of requests and items. It can help the team check whether simpler methods miss possible assignments. However, the result still depends on the correctness of input data and compatibility rules. The model also becomes more complicated when requests need sets of items, when quantities are involved, or when several goals must be considered together.

Global Matching does not automatically solve every question about fairness or priority. Maximizing the number of satisfied requests is only one possible objective, and the team must define its objective clearly.
##### Applying this specifically to solved the example:
This method considers all compatible item-request pairs and tries to satisfy the maximum number of requests.

One possible allocation is R1 → I4, R2 → I3, R3 → I1, and R4 → I2. 

R5 remains unsatisfied.

Result: 4/5 requests satisfied (80%).

This is the maximum possible result because only four backpacks are available. 

However, when several people have the same needs, an additional rule, such as registration order, is needed to decide who receives an item.


### 4.4. Proposed Comparison and Evaluation

The team plans to compare these solutions using the **same representative test cases**. The cases should include simple situations and more difficult situations, such as multiple requests for one item, strict requirements, accepted alternatives, missing information, and situations where no valid allocation is possible.

Possible evaluation measures include:

- **Satisfied requests:** How many valid requests receive a suitable item?
- **Constraint violations:** Does the solution suggest any incompatible or duplicate assignment?
- **Remaining items and unmet requests:** What is left after allocation, and why?
- **Explanation:** Can the organizer understand why a request was or was not satisfied?
- **Processing effort:** Does the method remain practical as the test data becomes larger?

The team should compare the solutions on the same problem scope and with the same confirmed data. A request count must not automatically be described as a count of people helped, because one person or receiving organization may have different needs in a future, larger version of the system.

**No experimental results are claimed at this proposal stage.** The expected comparison is a direction for later implementation and testing. The team will record the initial results, identify failures, and use those findings to decide what should be improved.

### 4.5. Further Directions

The meeting also raised several questions that require more discussion. If the available items are not enough, should the system maximize the number of satisfied requests, follow a priority confirmed by the organizer, or use another rule? If two allocation plans satisfy the same number of requests, how should the system choose between them? These rules are not yet finalized.

The team may also explore how to handle requests that contain multiple items, how to update an allocation when new donations arrive, and how to support larger receiving organizations. However, these ideas may change the original problem model. They should be considered as **future extensions**, not requirements that must all be completed in the first version.

Our current direction is to start with FCFS as a clear baseline, study Constraint-Aware Greedy as a possible improvement, and investigate Global Matching as another method for comparison. The final choice will depend on the agreed problem definition, implementation effort, and actual test results.
